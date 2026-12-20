"""Running a discovery session together. Pure: no BigQuery, no FastAPI.
Mirrors the live types in src/types/discovery.ts; change both together.

Who is in the room:
  staff        anyone signed in at Delfina. They can move the hats and remove any point.
  participant  someone listed on the session by email. They see the session, add their own
               points and remove their own points. They never see anyone's email address.
Everyone else gets "no such session".

The hat everyone wears is one value on the session (board.run.step), changed only by staff
through `control`, with a version so two people pressing "Next" at once move one step, not two.
Points are rows of their own (many people add them at the same moment). Every screen re-reads
the session and its points every few seconds; that is the only way changes spread.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Final, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .discovery import STEP_KEYS, DiscoveryRepo, SessionStatus, read_board

NoteBody = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Owner = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
NextStep = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Level = Literal["low", "high"]
MAX_NOTES_PER_SESSION: Final = 600
MAX_CHOSEN: Final = 10
IDEA_STEP: Final = "green"  # the points written under the Green hat are the session's use cases


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunControl(Strict):
    """POST /api/py/discovery/{id}/run (staff). start: begin at the first step. goto: move
    everyone to `step`. end: finish the session. reopen: carry on a finished session."""

    base_version: int = Field(ge=1)
    op_id: UUID
    action: Literal["start", "goto", "end", "reopen"]
    step: str | None = None

    @model_validator(mode="after")
    def _step(self) -> RunControl:
        if self.action == "goto" and self.step not in STEP_KEYS:
            raise ValueError("goto needs a step")
        if self.action != "goto" and self.step is not None:
            raise ValueError("only goto takes a step")
        return self


class NoteIn(Strict):
    """POST .../notes. note_id is chosen by the browser so a retried save never adds a point twice."""

    note_id: UUID
    step: str
    body: NoteBody

    @model_validator(mode="after")
    def _known_step(self) -> NoteIn:
        if self.step not in STEP_KEYS:
            raise ValueError("not a step")
        return self


class LiveNote(BaseModel):
    note_id: str
    step: str
    body: str
    author_name: str
    author_kind: Literal["delfina", "participant"]
    mine: bool
    created_at: datetime


class MySession(BaseModel):
    """One row of a participant's own list. No email addresses, no internal ids or counts."""

    session_id: str
    title: str
    company_name: str
    status: SessionStatus
    scheduled_at: datetime | None


def my_session(row: dict[str, Any]) -> MySession:
    return MySession(**{k: row.get(k) for k in MySession.model_fields})


class Rating(BaseModel):
    """Where a use case sits on the 2x2. Either side may still be unrated."""

    value: Level | None = None
    effort: Level | None = None


class Chosen(BaseModel):
    """A use case the group decided to take forward."""

    note_id: str
    owner: str | None = None  # a name as typed, never an email address
    next_step: str | None = None


class RatingIn(Strict):
    """POST /api/py/discovery/{id}/ideas/{note_id}/rating (staff). Replaces that use case's
    rating; both null clears it."""

    op_id: UUID
    value: Level | None
    effort: Level | None


class ChoiceIn(Strict):
    """POST /api/py/discovery/{id}/ideas/{note_id}/choice (staff). chosen false drops it from
    the list; owner and next_step are kept only while chosen."""

    op_id: UUID
    chosen: bool
    owner: Owner | None = None
    next_step: NextStep | None = None


class LiveMe(BaseModel):
    name: str
    kind: Literal["delfina", "participant"]
    can_control: bool


class LiveView(BaseModel):
    """What every screen in the room re-reads. No email addresses."""

    session_id: str
    title: str
    company_name: str
    framing_question: str | None
    status: SessionStatus
    step: str | None  # the step everyone is on, while running
    step_started_at: datetime | None
    minutes: dict[str, int]
    version: int
    facilitator_name: str
    participant_names: list[str]
    notes: list[LiveNote]
    held_at: datetime | None
    # The outcome: each use case's place on the 2x2 (by note_id) and the ones taken forward.
    ratings: dict[str, Rating]
    chosen: list[Chosen]
    server_time: datetime  # for the countdown: screens' own clocks differ
    me: LiveMe


def display_name(email: str) -> str:
    """How a Delfina person is shown: the part of their email before the @."""
    return email.split("@", 1)[0] or email


@dataclass(frozen=True)
class Seat:
    """The caller's place in a session."""

    email: str
    name: str
    kind: Literal["delfina", "participant"]

    @property
    def can_control(self) -> bool:
        return self.kind == "delfina"


def seat(row: dict[str, Any], email: str, is_staff: bool) -> Seat | None:
    """None = this person has no place in this session."""
    email = email.strip().lower()
    if is_staff:
        return Seat(email, display_name(email), "delfina")
    for person in read_board(row.get("board"))["participants"]:
        if person["email"] == email:
            return Seat(email, person["name"], "participant")
    return None


def _run_state(board: dict[str, Any]) -> tuple[str | None, datetime | None]:
    run = board.get("run") if isinstance(board.get("run"), dict) else {}
    step = run.get("step") if run.get("step") in STEP_KEYS else None
    try:
        started = datetime.fromisoformat(str(run.get("step_started_at"))) if step else None
    except ValueError:
        started = None
    return step, started


def outcome(board: dict[str, Any], idea_ids: set[str]) -> tuple[dict[str, Rating], list[Chosen]]:
    """The stored ratings and choices, limited to use cases that are still on the board and
    with anything malformed dropped."""
    ratings: dict[str, Rating] = {}
    raw = board.get("ratings") if isinstance(board.get("ratings"), dict) else {}
    for note_id, r in raw.items():
        if note_id in idea_ids and isinstance(r, dict):
            rating = Rating(
                value=r.get("value") if r.get("value") in ("low", "high") else None,
                effort=r.get("effort") if r.get("effort") in ("low", "high") else None,
            )
            if rating.value or rating.effort:
                ratings[note_id] = rating
    chosen: list[Chosen] = []
    for c in board.get("chosen") if isinstance(board.get("chosen"), list) else []:
        if isinstance(c, dict) and c.get("note_id") in idea_ids and all(x.note_id != c["note_id"] for x in chosen):
            chosen.append(Chosen(
                note_id=c["note_id"], owner=str(c["owner"])[:120] if c.get("owner") else None,
                next_step=str(c["next_step"])[:300] if c.get("next_step") else None,
            ))
    return ratings, chosen[:MAX_CHOSEN]


def live_view(row: dict[str, Any], who: Seat) -> LiveView:
    """`row`: the session row with `notes` and `server_time` (DiscoveryRepo.live)."""
    board = read_board(row.get("board"))
    step, started = _run_state(board)
    running = row["status"] == "running"
    seen: set[str] = set()
    notes = [
        LiveNote(
            note_id=str(n["note_id"]), step=str(n["hat"]), body=str(n["body"]),
            author_name=str(n.get("author_name") or "") or "Someone",
            # "delphina" is the old spelling, still in notes written before the rename.
            author_kind="delfina" if n.get("author_kind") in ("delfina", "delphina") else "participant",
            mine=str(n.get("author_email") or "").lower() == who.email, created_at=n["created_at"],
        )
        for n in row.get("notes") or []
        # Once each: two saves of one point landing at the same instant must not show it twice.
        if n.get("hat") in STEP_KEYS and str(n["note_id"]) not in seen and not seen.add(str(n["note_id"]))
    ]
    ratings, chosen = outcome(board, {n.note_id for n in notes if n.step == IDEA_STEP})
    return LiveView(
        session_id=row["session_id"], title=row["title"], company_name=row["company_name"],
        framing_question=row.get("framing_question"), status=row["status"],
        step=step if running else None, step_started_at=started if running else None,
        minutes=board["minutes"], version=row["version"], facilitator_name=display_name(row["facilitator_email"]),
        participant_names=[p["name"] for p in board["participants"]], notes=notes, held_at=row.get("held_at"),
        ratings=ratings, chosen=chosen, server_time=row["server_time"],
        me=LiveMe(name=who.name, kind=who.kind, can_control=who.can_control),
    )


# ------------------------------------------------------------------ the hats (staff)


@dataclass(frozen=True)
class ControlResult:
    kind: Literal["applied", "not_found", "conflict", "invalid"]
    code: str | None = None


def control(repo: DiscoveryRepo, session_id: str, body: RunControl, actor: str, *, now: Callable[[], datetime]) -> ControlResult:
    current = repo.get_session(session_id)
    if current is None:
        return ControlResult("not_found")
    op_id = str(body.op_id)
    if current.get("last_save_id") == op_id:
        return ControlResult("applied")  # a retry of a move that went through
    if current["version"] != body.base_version:
        return ControlResult("conflict")
    status = current["status"]
    board = read_board(current.get("board"))
    at = now()
    columns: dict[str, Any] = {}
    if body.action == "start":
        if status != "planned":
            return ControlResult("invalid", "already_started")
        columns = {"status": "running", "held_at": at}
        board["run"] = {"step": STEP_KEYS[0], "step_started_at": at.isoformat()}
    elif body.action == "goto":
        if status != "running":
            return ControlResult("invalid", "not_running")
        board["run"] = {"step": body.step, "step_started_at": at.isoformat()}
    elif body.action == "end":
        if status != "running":
            return ControlResult("invalid", "not_running")
        columns = {"status": "done"}
    else:  # reopen
        if status != "done":
            return ControlResult("invalid", "not_finished")
        columns = {"status": "running"}
        step, _ = _run_state(board)
        board["run"] = {"step": step or STEP_KEYS[-1], "step_started_at": at.isoformat()}
    repo.update_session(session_id, base_version=body.base_version, op_id=op_id, actor=actor, columns=columns, board=board)
    after = repo.get_session(session_id)
    if after is None:
        return ControlResult("not_found")
    return ControlResult("applied" if after.get("last_save_id") == op_id else "conflict")


# ------------------------------------------------------------------ points (everyone in the room)

NoteResult = Literal["applied", "not_running", "wrong_step", "full"]


def add_note(row: dict[str, Any], who: Seat, body: NoteIn, write: Callable[..., None]) -> NoteResult:
    """`row`: the live read. A point belongs to the hat it was written under: the one everyone
    is on, or the one just before it (so a point typed as the hat changed is not lost)."""
    if row["status"] != "running":
        return "not_running"
    if any(str(n.get("note_id")) == str(body.note_id) for n in row.get("notes") or []):
        return "applied"  # a retry
    step, _ = _run_state(read_board(row.get("board")))
    here = STEP_KEYS.index(step) if step else -1
    if STEP_KEYS.index(body.step) not in (here, here - 1) or here < 0:
        return "wrong_step"
    if len(row.get("notes") or []) >= MAX_NOTES_PER_SESSION:
        return "full"
    write(note_id=str(body.note_id), step=body.step, body=body.body, email=who.email, name=who.name, kind=who.kind)
    return "applied"


# ------------------------------------------------------------------ the outcome (staff)

OutcomeResult = Literal["applied", "not_found", "not_an_idea", "not_started", "too_many", "busy"]


def _change_board(
    repo: Any, session_id: str, note_id: str, op_id: str, actor: str,
    mutate: Callable[[dict[str, Any], set[str]], OutcomeResult | None],
) -> OutcomeResult:
    """Read the session, change its board, save against the version just read. Rating one use
    case never conflicts with rating another or with a hat change, so when someone else saved
    in between, this reads again and re-applies (a few times) instead of failing. Each read
    also tells whether the previous attempt landed, so there is no separate read-back."""
    for attempt in range(4):
        row = repo.live(session_id)
        if row is None:
            return "not_found"
        if row.get("last_save_id") == op_id:
            return "applied"  # this attempt's save, or an earlier send of the same request
        if attempt == 3:
            break
        if row["status"] == "planned":
            return "not_started"
        ideas = {str(n["note_id"]) for n in row.get("notes") or [] if n.get("hat") == IDEA_STEP}
        if note_id not in ideas:
            return "not_an_idea"
        board = read_board(row.get("board"))
        refused = mutate(board, ideas)
        if refused is not None:
            return refused
        repo.update_session(session_id, base_version=row["version"], op_id=op_id, actor=actor, columns={}, board=board)
    return "busy"


def set_rating(repo: Any, session_id: str, note_id: str, body: RatingIn, actor: str) -> OutcomeResult:
    def mutate(board: dict[str, Any], ideas: set[str]) -> OutcomeResult | None:
        ratings = dict(board.get("ratings") if isinstance(board.get("ratings"), dict) else {})
        if body.value is None and body.effort is None:
            ratings.pop(note_id, None)
        else:
            ratings[note_id] = {"value": body.value, "effort": body.effort}
        board["ratings"] = ratings
        return None

    return _change_board(repo, session_id, note_id, str(body.op_id), actor, mutate)


def set_choice(repo: Any, session_id: str, note_id: str, body: ChoiceIn, actor: str) -> OutcomeResult:
    def mutate(board: dict[str, Any], ideas: set[str]) -> OutcomeResult | None:
        # Entries whose use case has since been removed are dropped here, so they never count.
        stored = board.get("chosen") if isinstance(board.get("chosen"), list) else []
        current = [c for c in stored if isinstance(c, dict) and c.get("note_id") in ideas]
        others = [c for c in current if c.get("note_id") != note_id]
        if body.chosen:
            if len(others) >= MAX_CHOSEN:
                return "too_many"
            # Keeps its place in the list when only the owner or next step changes.
            entry = {"note_id": note_id, "owner": body.owner, "next_step": body.next_step}
            at = next((i for i, c in enumerate(current) if c.get("note_id") == note_id), None)
            board["chosen"] = [*others, entry] if at is None else [*current[:at], entry, *current[at + 1:]]
        else:
            board["chosen"] = others
        return None

    return _change_board(repo, session_id, note_id, str(body.op_id), actor, mutate)
