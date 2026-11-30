"""Votes on success criteria by a PoV's prospect members. Pure: no BigQuery, no FastAPI.

Two kinds, each open in one status only:
  importance  while the plan is being agreed (collaborating): 3 must have, 2 important, 1 nice to have
  outcome     once the plan is locked:                        100 met, 50 partly met, 0 not met

Only invited prospect members vote (Delphina does not vote on its own proof), one vote per
person per criterion per kind, changeable while that kind is open. Votes never change the plan:
the recorded weights and the recorded score stay Delphina's; what members say is shown beside
them. A vote counts only while its voter is still invited.

Mirrors src/types/pov-votes.ts. Change both together.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, model_validator

VoteKind = Literal["importance", "outcome"]
VALUES: Final[dict[str, tuple[int, ...]]] = {"importance": (1, 2, 3), "outcome": (0, 50, 100)}
OPEN_IN: Final[dict[str, str]] = {"importance": "collaborating", "outcome": "locked"}
# A member average this far from the recorded score (0/50/100) is worth a second look.
DIFFERS_BY: Final = 25


def open_kind(status: str) -> str | None:
    """Which kind of vote can be cast in this status."""
    return next((kind for kind, at in OPEN_IN.items() if at == status), None)


class VoteIn(BaseModel):
    """POST .../criteria/{id}/vote. value null takes the vote back."""

    model_config = ConfigDict(extra="forbid")

    kind: VoteKind
    value: int | None

    @model_validator(mode="after")
    def _allowed(self) -> VoteIn:
        if self.value is not None and self.value not in VALUES[self.kind]:
            raise ValueError("not a value for this kind of vote")
        return self


class Voter(BaseModel):
    stakeholder_id: str
    name: str


class Vote(BaseModel):
    criterion_id: str
    stakeholder_id: str
    kind: VoteKind
    value: int


class CriterionVotes(BaseModel):
    criterion_id: str
    importance_count: int
    importance_mean: float | None  # one decimal
    # The weight the importance votes point to. None until every criterion has a vote.
    suggested_weight: int | None
    outcome_count: int
    outcome_mean: float | None  # one decimal, 0 to 100
    # Members' average is DIFFERS_BY or more away from the recorded score.
    differs: bool


class Votes(BaseModel):
    """Everything about votes on one plan. Voters are named by stakeholder, never by email."""

    voters: list[Voter]
    votes: list[Vote]
    by_criterion: list[CriterionVotes]
    # Weighted like the recorded score, from members' average outcome per criterion.
    # None until every criterion that carries weight has an outcome vote.
    members_score: float | None
    # The kind that can be cast right now, if any.
    open: VoteKind | None


def _one(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def suggested_weights(means: list[Decimal]) -> list[int]:
    """Whole weights adding up to 100, in proportion to each criterion's average importance
    (largest remainders get the leftover points; earlier rows win ties)."""
    total = sum(means, Decimal(0))
    if not means or total <= 0:
        return []
    exact = [m * 100 / total for m in means]
    floors = [int(x) for x in exact]
    by_remainder = sorted(range(len(exact)), key=lambda i: (-(exact[i] - floors[i]), i))
    for i in by_remainder[: 100 - sum(floors)]:
        floors[i] += 1
    return floors


def names_of(stakeholders: list[dict[str, Any]]) -> dict[str, str]:
    return {str(s.get("stakeholder_id")): str(s.get("name") or "") for s in stakeholders}


def votes_view(
    *,
    status: str,
    criteria: list[dict[str, Any]],
    stakeholders: list[dict[str, Any]],
    invited: dict[str, str],
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """`invited`: stakeholder_id -> email of the prospect members who can sign in now
    (pov_guest.invited_stakeholders). `rows`: criterion_vote rows {criterion_id, voter_email,
    kind, value} for this PoV, newest first: should a person ever have two rows for one vote,
    the newest stands."""
    # One person, one voter: if an email is on two invited stakeholder rows, the lowest id is
    # theirs (the same rule as pov_repo.guest_access, so "my vote" is found again).
    by_email: dict[str, str] = {}
    for sid in sorted(invited):
        by_email.setdefault(invited[sid], sid)
    names = names_of(stakeholders)
    voter_ids = sorted(by_email.values(), key=lambda s: (names.get(s, ""), s))
    live = [str(c.get("criterion_id")) for c in criteria]

    votes: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for r in rows:
        sid = by_email.get(str(r.get("voter_email") or "").strip().lower())
        cid, kind, value = str(r.get("criterion_id")), str(r.get("kind")), r.get("value")
        if sid is None or cid not in live or value not in VALUES.get(kind, ()) or (cid, sid, kind) in seen:
            continue
        seen.add((cid, sid, kind))
        votes.append({"criterion_id": cid, "stakeholder_id": sid, "kind": kind, "value": int(value)})  # type: ignore[arg-type]

    def mean(cid: str, kind: str) -> tuple[int, Decimal | None]:
        values = [Decimal(v["value"]) for v in votes if v["criterion_id"] == cid and v["kind"] == kind]
        return len(values), (sum(values, Decimal(0)) / len(values) if values else None)

    importance = {cid: mean(cid, "importance") for cid in live}
    outcome = {cid: mean(cid, "outcome") for cid in live}
    complete = bool(live) and all(importance[cid][1] is not None for cid in live)
    weights = suggested_weights([importance[cid][1] for cid in live]) if complete else []  # type: ignore[misc]

    by_criterion = []
    for i, c in enumerate(criteria):
        cid = live[i]
        (n_imp, m_imp), (n_out, m_out) = importance[cid], outcome[cid]
        score = c.get("score")
        by_criterion.append({
            "criterion_id": cid,
            "importance_count": n_imp,
            "importance_mean": _one(m_imp) if m_imp is not None else None,
            "suggested_weight": weights[i] if weights else None,
            "outcome_count": n_out,
            "outcome_mean": _one(m_out) if m_out is not None else None,
            "differs": m_out is not None and score is not None and abs(m_out - Decimal(str(score))) >= DIFFERS_BY,
        })

    weighted = [(Decimal(str(c.get("weight_pct") or 0)), outcome[live[i]][1]) for i, c in enumerate(criteria)]
    carrying = [(w, m) for w, m in weighted if w > 0]
    members_score = None
    if carrying and all(m is not None for _, m in carrying):
        members_score = _one(sum((w * m for w, m in carrying), Decimal(0)) / 100)  # type: ignore[operator]

    return {
        "voters": [{"stakeholder_id": sid, "name": names.get(sid, "")} for sid in voter_ids],
        "votes": votes,
        "by_criterion": by_criterion,
        "members_score": members_score,
        "open": open_kind(status),
    }


CastResult = Literal["applied", "not_found", "closed"]


def cast(*, status: str, criterion: dict[str, Any] | None, body: VoteIn, write: Any) -> CastResult:
    """One member's vote. The caller has checked they are an invited prospect on this PoV.
    `write(value)` saves it (None takes it back)."""
    if criterion is None:
        return "not_found"
    if OPEN_IN[body.kind] != status:
        return "closed"
    write(body.value)
    return "applied"


def build_vote_sql(*, vote_table: str, pov_table: str, criterion_table: str, clear: bool) -> str:
    """One statement. It writes nothing unless the plan is in the status this kind is open in and
    the criterion is live, so a vote can never land late. Parameters: @pov_id, @criterion_id,
    @email, @kind, @status, and @value unless clearing."""
    if clear:
        return (
            f"DELETE FROM `{vote_table}` WHERE pov_id = @pov_id AND criterion_id = @criterion_id "
            "AND voter_email = @email AND kind = @kind "
            f"AND EXISTS (SELECT 1 FROM `{pov_table}` WHERE pov_id = @pov_id AND status = @status AND deleted_at IS NULL)"
        )
    return (
        f"MERGE `{vote_table}` t USING (\n"
        "  SELECT c.pov_id, c.criterion_id\n"
        f"  FROM `{criterion_table}` c JOIN `{pov_table}` p ON p.pov_id = c.pov_id\n"
        "  WHERE c.pov_id = @pov_id AND c.criterion_id = @criterion_id AND c.deleted_at IS NULL\n"
        "    AND p.status = @status AND p.deleted_at IS NULL\n"
        ") s ON t.pov_id = s.pov_id AND t.criterion_id = s.criterion_id AND t.voter_email = @email AND t.kind = @kind\n"
        "WHEN MATCHED THEN UPDATE SET value = @value, updated_at = CURRENT_TIMESTAMP()\n"
        "WHEN NOT MATCHED THEN INSERT (pov_id, criterion_id, voter_email, kind, value, cast_at, updated_at)\n"
        "  VALUES (s.pov_id, s.criterion_id, @email, @kind, @value, CURRENT_TIMESTAMP(), CURRENT_TIMESTAMP())"
    )
