"""What a prospect (someone from the customer's side, invited to a PoV) may see and change.

No BigQuery or FastAPI imports. Three rules, each in one place:

1. ACCESS. A prospect is on a PoV when a live `pov_member` row with role 'prospect' points at a
   stakeholder who is still on that plan, still active, and has the same email. Removing the
   invitation, marking the person as left, deleting them or changing their email each end
   access at once. Drafts are Delphina's working copy: a prospect sees a plan from
   "collaborating" on.
2. WHAT THEY SEE. `guest_plan` builds the prospect's copy of a plan from an explicit list of
   fields. Anything not listed is not sent, so a field added to the staff view stays private
   until someone adds it here on purpose. The response models forbid extra fields as a second net.
3. WHAT THEY CHANGE. Pain points and success criteria, before lock, through request models that
   contain only the fields a prospect may set. Weights, who scores, evidence, results,
   verification, stakeholders, dates, status and the team are Delphina's.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .pov_items import (
    CriterionCreate,
    CriterionPatch,
    EvidenceSource,
    MilestoneKind,
    Minor,
    PainPointCreate,
    PainPointPatch,
    Role,
    SolveBucket,
    Text120,
    Text300,
    Text500,
    ValueSource,
)
from .pov_models import PovDecision, PovStatus, Team
from .pov_votes import Votes

GUEST_STATUSES = ("collaborating", "locked", "decided")  # never 'draft'


def access_sql(member_table: str, stakeholder_table: str, pov_table: str, *, one_pov: bool) -> str:
    """Rule 1 as SQL. Parameters: @email, and @pov_id when `one_pov`. One row per PoV the
    person is on: pov_id, stakeholder_id, name, status."""
    statuses = ", ".join(f"'{s}'" for s in GUEST_STATUSES)
    return (
        "SELECT p.pov_id, s.stakeholder_id, s.name, p.status "
        f"FROM `{member_table}` m "
        f"JOIN `{stakeholder_table}` s ON s.pov_id = m.pov_id AND s.stakeholder_id = m.stakeholder_id "
        f"JOIN `{pov_table}` p ON p.pov_id = m.pov_id "
        "WHERE LOWER(m.email) = @email AND m.role = 'prospect' AND m.removed_at IS NULL "
        "AND s.deleted_at IS NULL AND s.is_active = TRUE AND LOWER(s.email) = @email "
        f"AND p.deleted_at IS NULL AND p.status IN ({statuses})" + (" AND m.pov_id = @pov_id" if one_pov else "")
    )


def invited_stakeholders(members: list[dict[str, Any]], stakeholders: list[dict[str, Any]]) -> dict[str, str]:
    """Rule 1 over rows already read: stakeholder_id -> email for everyone who can sign in."""
    live = {
        str(s.get("stakeholder_id")): str(s.get("email") or "").strip().lower()
        for s in stakeholders
        if s.get("is_active") is True and s.get("email")
    }
    out: dict[str, str] = {}
    for m in members:
        sid, email = str(m.get("stakeholder_id") or ""), str(m.get("email") or "").strip().lower()
        if m.get("role") == "prospect" and sid in live and live[sid] == email:
            out[sid] = email
    return out


# ------------------------------------------------------------------ what a prospect sees


class _Guest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GuestPov(_Guest):
    pov_id: str
    title: str
    prospect_name: str
    status: PovStatus
    decision: PovDecision | None
    currency: str
    start_date: date | None
    end_date: date | None
    baseline_end_date: date | None
    go_threshold: int | None
    no_go_threshold: int | None
    seq: int
    updated_at: datetime


class GuestPainPoint(_Guest):
    pain_point_id: str
    title: str
    description: str | None
    raised_by: str | None
    value_low_minor: int | None
    value_high_minor: int | None
    value_basis: str | None
    value_source: ValueSource | None
    verified: bool  # that Delphina verified the figure; not who
    solve_bucket: SolveBucket | None
    position: float | None
    version: int
    mine: bool  # this person added it (so they may delete it)


class GuestCriterion(_Guest):
    criterion_id: str
    statement: str
    target_value: float | None
    unit: str | None
    is_yes_no: bool
    weight_pct: int
    scorer_id: str | None
    evidence_source: EvidenceSource | None
    result_value: float | None
    score: float | None
    measurement_ref: str | None
    position: float | None
    version: int
    mine: bool


class GuestStakeholder(_Guest):
    stakeholder_id: str
    name: str
    job_title: str | None
    roles: list[Role]
    is_active: bool
    me: bool  # no emails: colleagues' addresses are not this app's to hand out


class GuestMilestone(_Guest):
    milestone_id: str
    kind: MilestoneKind
    due_date: date | None
    completed_at: datetime | None


class GuestLink(_Guest):
    criterion_id: str
    pain_point_id: str


class GuestInvestment(_Guest):
    """The total only. The hours behind it stay with Delphina."""

    total_minor: int
    currency: Literal["USD"]


class GuestPlan(_Guest):
    pov: GuestPov
    pain_points: list[GuestPainPoint]
    stakeholders: list[GuestStakeholder]
    criteria: list[GuestCriterion]
    links: list[GuestLink]
    milestones: list[GuestMilestone]
    investment: GuestInvestment | None
    team: Team  # their Delphina contacts
    # Members' votes on the success criteria: voters by stakeholder and name, never by email.
    votes: Votes | None = None
    can_edit: bool  # pain points and success criteria, until the plan locks


class GuestPovListItem(_Guest):
    pov_id: str
    title: str
    prospect_name: str
    status: PovStatus
    decision: PovDecision | None
    updated_at: datetime


class Me(_Guest):
    email: str
    kind: Literal["delphina", "prospect"]
    is_admin: bool


def _pick(row: Any, fields: tuple[str, ...]) -> dict[str, Any]:
    get = row.get if isinstance(row, dict) else (lambda f: getattr(row, f, None))
    return {f: get(f) for f in fields}


_POV = ("pov_id", "title", "prospect_name", "status", "decision", "currency", "start_date", "end_date",
        "baseline_end_date", "go_threshold", "no_go_threshold", "seq", "updated_at")
_PAIN = ("pain_point_id", "title", "description", "raised_by", "value_low_minor", "value_high_minor",
         "value_basis", "value_source", "solve_bucket", "position", "version")
_CRITERION = ("criterion_id", "statement", "target_value", "unit", "is_yes_no", "weight_pct", "scorer_id",
              "evidence_source", "result_value", "score", "measurement_ref", "position", "version")
_STAKEHOLDER = ("stakeholder_id", "name", "job_title", "roles", "is_active")
_MILESTONE = ("milestone_id", "kind", "due_date", "completed_at")
_LINK = ("criterion_id", "pain_point_id")


def _mine(row: dict[str, Any], email: str) -> bool:
    return str(row.get("created_by") or "").strip().lower() == email


def guest_plan(plan: dict[str, Any], *, email: str, stakeholder_id: str) -> GuestPlan:
    """Rule 2. `plan` is what the staff plan read returns (pov_lock_service.get_plan)."""
    pov = _pick(plan["pov"], _POV)
    investment = plan.get("investment")
    return GuestPlan(
        pov=GuestPov(**pov),
        pain_points=[
            GuestPainPoint(**_pick(r, _PAIN), verified=r.get("verified_at") is not None, mine=_mine(r, email))
            for r in plan["pain_points"]
        ],
        stakeholders=[
            GuestStakeholder(**_pick(r, _STAKEHOLDER), me=r.get("stakeholder_id") == stakeholder_id) for r in plan["stakeholders"]
        ],
        criteria=[GuestCriterion(**_pick(r, _CRITERION), mine=_mine(r, email)) for r in plan["criteria"]],
        links=[GuestLink(**_pick(r, _LINK)) for r in plan["links"]],
        milestones=[GuestMilestone(**_pick(r, _MILESTONE)) for r in plan["milestones"]],
        investment=GuestInvestment(total_minor=investment["total_minor"], currency=investment["currency"]) if investment else None,
        team=Team(**plan.get("team", {})),
        votes=plan.get("votes"),
        can_edit=pov["status"] == "collaborating",
    )


# ------------------------------------------------------------------ what a prospect changes


class _GuestWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a field not listed below is a 422, never ignored


def _sent(model: BaseModel) -> dict[str, Any]:
    return {f: getattr(model, f) for f in model.model_fields_set}


class GuestPainPointCreate(_GuestWrite):
    op_id: UUID | None = None
    title: Text120
    description: Text500 | None = None
    value_low_minor: Minor | None = None
    value_high_minor: Minor | None = None
    value_basis: Text300 | None = None
    solve_bucket: SolveBucket | None = None

    def as_staff(self, raised_by: str) -> PainPointCreate:
        return PainPointCreate(**_sent(self), raised_by=raised_by)  # raised by the person adding it


class GuestPainPointPatch(_GuestWrite):
    base_version: int = Field(ge=1)
    op_id: UUID
    title: Text120 | None = None
    description: Text500 | None = None
    value_low_minor: Minor | None = None
    value_high_minor: Minor | None = None
    value_basis: Text300 | None = None
    solve_bucket: SolveBucket | None = None

    def as_staff(self) -> PainPointPatch:
        return PainPointPatch(**_sent(self))  # no value_source: a prospect never verifies a figure


class GuestCriterionCreate(_GuestWrite):
    op_id: UUID | None = None
    statement: Text300
    target_value: Annotated[float, Field(ge=-1e12, le=1e12)] | None = None
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] | None = None
    is_yes_no: bool = False

    def as_staff(self) -> CriterionCreate:
        return CriterionCreate(**_sent(self))  # weight 0, no scorer: Delphina sets those


class GuestCriterionPatch(_GuestWrite):
    base_version: int = Field(ge=1)
    op_id: UUID
    statement: Text300 | None = None
    target_value: Annotated[float, Field(ge=-1e12, le=1e12)] | None = None
    unit: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] | None = None
    is_yes_no: bool | None = None

    @model_validator(mode="after")
    def _something(self) -> GuestCriterionPatch:
        if not self.model_fields_set - {"base_version", "op_id"}:
            raise ValueError("no fields to change")
        return self

    def as_staff(self) -> CriterionPatch:
        return CriterionPatch(**_sent(self))


# ------------------------------------------------------------------ inviting (Delphina staff)


class AccessIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op_id: UUID


@dataclass(frozen=True)
class AccessResult:
    kind: Literal["applied", "not_found", "invalid"]
    code: str | None = None


def invite(
    *,
    stakeholder: dict[str, Any] | None,
    already_invited: bool,
    is_staff: Callable[[str], bool] | None,
    write: Callable[[str], None],
) -> AccessResult:
    """Let a stakeholder sign in to their PoV. The caller has already checked that the person
    asking may change the plan. `write(email)` adds the invitation."""
    if stakeholder is None:
        return AccessResult("not_found")
    email = str(stakeholder.get("email") or "").strip().lower()
    if not email:
        return AccessResult("invalid", "stakeholder_has_no_email")
    if stakeholder.get("is_active") is not True:
        return AccessResult("invalid", "stakeholder_left")
    # Delphina people are staff or nothing: a staff email is never also a prospect.
    if is_staff is None:
        return AccessResult("invalid", "cannot_check_staff")  # no way to check: refuse
    if is_staff(email):
        return AccessResult("invalid", "is_delphina_staff")
    if not already_invited:
        write(email)
    return AccessResult("applied")
