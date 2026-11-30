"""Discovery sessions: a 30-minute Six Thinking Hats brainstorm with a customer or prospect.
Pure: no BigQuery, no FastAPI. Mirrors src/types/discovery.ts; change both together.

A session belongs to exactly one customer account or one PoV's prospect. Anyone at Delphina
can see and change a session. The people from the customer's side who take part are listed on
the session by email (the facilitator adds them); they sign in with that email to join the run.

The session row carries a `board` document for what one person at a time changes: the
participants and the minutes per step now, and (from the Run and Review slices) the active
hat, the ratings and the chosen use cases. Points added by participants are rows of their own.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Final, Literal, Protocol
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

BOARD_VERSION: Final = 1
MAX_PARTICIPANTS: Final = 10  # the method works for 3 to 10 people
SESSION_MINUTES: Final = 30

# The steps of a session, in order: key, hat colour, name, default minutes.
STEPS: Final[tuple[tuple[str, str, str, int], ...]] = (
    ("intro", "none", "Introductions and rules", 3),
    ("blue_open", "blue", "Blue hat: the goal", 2),
    ("white", "white", "White hat: facts", 5),
    ("green", "green", "Green hat: ideas", 7),
    ("red", "red", "Red hat: gut feel", 2),
    ("yellow", "yellow", "Yellow hat: benefits", 4),
    ("black", "black", "Black hat: risks", 4),
    ("blue_close", "blue", "Blue hat: wrap-up", 3),
)
STEP_KEYS: Final = tuple(key for key, *_ in STEPS)
DEFAULT_MINUTES: Final[dict[str, int]] = {key: minutes for key, _, _, minutes in STEPS}

SessionStatus = Literal["planned", "running", "done"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
PersonName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
]
RecordId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,80}$")]  # account ids run to "acct_" + 64
Company = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Participant(Strict):
    """Someone from the customer's side who takes part."""

    email: Email
    name: PersonName


def _check_minutes(minutes: dict[str, int]) -> dict[str, int]:
    if set(minutes) != set(STEP_KEYS):
        raise ValueError("minutes must name every step once")
    if any(not 1 <= m <= 20 for m in minutes.values()):
        raise ValueError("each step takes 1 to 20 minutes")
    return {key: minutes[key] for key in STEP_KEYS}


def _check_participants(people: list[Participant]) -> list[Participant]:
    if len(people) > MAX_PARTICIPANTS:
        raise ValueError("too many participants")
    if len({p.email for p in people}) != len(people):
        raise ValueError("a participant is listed twice")
    return people


class SessionCreate(Strict):
    """POST /api/py/discovery. Link it to a customer account (account_id + company_name, as
    the account picker shows them) or to a PoV (pov_id; the company is that PoV's prospect)."""

    op_id: UUID | None = None  # a retried create with the same op_id returns the session already made
    title: Title
    account_id: RecordId | None = None
    company_name: Company | None = None
    pov_id: RecordId | None = None
    framing_question: Question | None = None

    @model_validator(mode="after")
    def _one_link(self) -> SessionCreate:
        if (self.account_id is None) == (self.pov_id is None):
            raise ValueError("link the session to a customer account or to a PoV, not both")
        if self.account_id is not None and self.company_name is None:
            raise ValueError("company_name is needed with account_id")
        if self.pov_id is not None and self.company_name is not None:
            raise ValueError("company_name comes from the PoV")
        return self


class SessionPatch(Strict):
    """PATCH /api/py/discovery/{id}. Only the fields sent change. The link (account or PoV)
    is fixed once the session exists."""

    base_version: int = Field(ge=1)
    op_id: UUID
    title: Title | None = None
    framing_question: Question | None = None  # null clears it
    facilitator_email: Email | None = None
    scheduled_at: datetime | None = None  # null clears it
    participants: list[Participant] | None = None
    minutes: dict[str, int] | None = None

    @model_validator(mode="after")
    def _valid(self) -> SessionPatch:
        sent = self.model_fields_set - {"base_version", "op_id"}
        if not sent:
            raise ValueError("no fields to change")
        for required in ("title", "facilitator_email", "participants", "minutes"):
            if required in sent and getattr(self, required) is None:
                raise ValueError(f"{required} cannot be null")
        if self.scheduled_at is not None and self.scheduled_at.tzinfo is None:
            raise ValueError("scheduled_at needs a time zone")
        if self.participants is not None:
            _check_participants(self.participants)
        if self.minutes is not None:
            self.minutes = _check_minutes(self.minutes)
        return self


class SessionListItem(BaseModel):
    session_id: str
    title: str
    company_name: str
    account_id: str | None
    pov_id: str | None
    status: SessionStatus
    facilitator_email: str
    scheduled_at: datetime | None
    held_at: datetime | None
    participant_count: int
    note_count: int
    use_case_count: int
    updated_at: datetime


class SessionView(BaseModel):
    session_id: str
    title: str
    company_name: str
    account_id: str | None
    pov_id: str | None
    framing_question: str | None
    status: SessionStatus
    facilitator_email: str
    scheduled_at: datetime | None
    held_at: datetime | None
    participants: list[Participant]
    minutes: dict[str, int]
    note_count: int
    use_case_count: int
    version: int
    created_by: str
    created_at: datetime
    updated_by: str
    updated_at: datetime


class SessionConflict(BaseModel):
    code: Literal["version_conflict"]
    current: SessionView


# ------------------------------------------------------------------ the board document


def new_board() -> dict[str, Any]:
    return {"v": BOARD_VERSION, "participants": [], "minutes": dict(DEFAULT_MINUTES)}


def read_board(raw: Any) -> dict[str, Any]:
    """The stored board with anything missing or malformed replaced by its default, so one bad
    document never breaks the page."""
    board = raw if isinstance(raw, dict) else {}
    people = []
    for p in board.get("participants") or []:
        try:
            people.append(Participant(**p).model_dump())
        except Exception:  # noqa: BLE001 - skip a malformed entry rather than fail the session
            continue
    try:
        minutes = _check_minutes({k: int(v) for k, v in (board.get("minutes") or {}).items()})
    except Exception:  # noqa: BLE001
        minutes = dict(DEFAULT_MINUTES)
    return {**board, "v": BOARD_VERSION, "participants": people[:MAX_PARTICIPANTS], "minutes": minutes}


def view(row: dict[str, Any]) -> SessionView:
    board = read_board(row.get("board"))
    return SessionView(**{k: v for k, v in row.items() if k != "board"}, participants=board["participants"], minutes=board["minutes"])


def list_item(row: dict[str, Any]) -> SessionListItem:
    board = read_board(row.get("board"))
    fields = SessionListItem.model_fields
    return SessionListItem(**{k: v for k, v in row.items() if k in fields}, participant_count=len(board["participants"]))


# ------------------------------------------------------------------ the rules


class DiscoveryRepo(Protocol):
    def list_sessions(self) -> list[dict[str, Any]]: ...
    def get_session(self, session_id: str) -> dict[str, Any] | None: ...
    def insert_session(self, row: dict[str, Any]) -> None: ...
    def update_session(self, session_id: str, *, base_version: int, op_id: str, actor: str, columns: dict[str, Any], board: dict[str, Any] | None) -> None:
        """One versioned UPDATE. Changes nothing unless the row is still at base_version."""
        ...

    def remove_session(self, session_id: str, *, base_version: int, op_id: str, actor: str) -> None: ...


@dataclass(frozen=True)
class Result:
    kind: Literal["applied", "not_found", "conflict", "invalid"]
    session: SessionView | None = None
    code: str | None = None


def create_session(
    repo: DiscoveryRepo, body: SessionCreate, actor: str, *, prospect_of: Callable[[str], str | None]
) -> Result:
    """`prospect_of(pov_id)` gives that PoV's prospect name, or None when there is no such PoV."""
    session_id = str(body.op_id or uuid4())  # the op id IS the session id: a retry finds the row
    existing = repo.get_session(session_id)
    if existing is not None:
        return Result("applied", view(existing))
    company = body.company_name
    if body.pov_id is not None:
        company = prospect_of(body.pov_id)
        if company is None:
            return Result("invalid", code="pov_not_found")
    repo.insert_session({
        "session_id": session_id, "title": body.title, "company_name": company, "account_id": body.account_id,
        "pov_id": body.pov_id, "framing_question": body.framing_question, "status": "planned",
        "facilitator_email": actor, "board": new_board(), "actor": actor,
    })
    made = repo.get_session(session_id)
    return Result("applied", view(made)) if made else Result("not_found")


def patch_session(
    repo: DiscoveryRepo, session_id: str, body: SessionPatch, actor: str, *, is_staff: Callable[[str], bool] | None
) -> Result:
    current = repo.get_session(session_id)
    if current is None:
        return Result("not_found")
    op_id = str(body.op_id)
    if current.get("last_save_id") == op_id:
        return Result("applied", view(current))  # a retry of a save that went through
    if current["version"] != body.base_version:
        return Result("conflict", view(current))
    sent = body.model_fields_set - {"base_version", "op_id"}
    board = read_board(current.get("board"))
    # People with a Delphina sign-in are staff here, never participants: the facilitator is
    # one of them, a participant is none of them. No way to check = refuse.
    def staff(email: str) -> bool | None:
        """None = it could not be checked (no checker, or the lookup failed)."""
        if is_staff is None:
            return None
        try:
            return bool(is_staff(email))
        except Exception:  # noqa: BLE001 - a failed lookup is "could not check", never a server error
            return None

    if "facilitator_email" in sent:
        known_staff = staff(body.facilitator_email or "")
        if known_staff is None:
            return Result("invalid", code="cannot_check_staff")
        if not known_staff:
            return Result("invalid", code="facilitator_not_staff")
    if "participants" in sent:
        known = {p["email"] for p in board["participants"]}
        for person in body.participants or []:
            if person.email in known:
                continue  # already on the session: checked when they were added
            is_delphina = staff(person.email)
            if is_delphina is None:
                return Result("invalid", code="cannot_check_staff")
            if is_delphina:
                return Result("invalid", code="participant_is_staff")
        board["participants"] = [p.model_dump() for p in body.participants or []]
    if "minutes" in sent:
        board["minutes"] = body.minutes
    columns = {f: getattr(body, f) for f in ("title", "framing_question", "facilitator_email", "scheduled_at") if f in sent}
    repo.update_session(
        session_id, base_version=body.base_version, op_id=op_id, actor=actor, columns=columns,
        board=board if sent & {"participants", "minutes"} else None,
    )
    after = repo.get_session(session_id)
    if after is None:
        return Result("not_found")
    return Result("applied" if after.get("last_save_id") == op_id else "conflict", view(after))


def remove_session(repo: DiscoveryRepo, session_id: str, *, base_version: int, op_id: UUID, actor: str) -> Result:
    current = repo.get_session(session_id)
    if current is None:
        return Result("applied")  # already gone: removing twice is fine
    if current["version"] != base_version:
        return Result("conflict", view(current))
    repo.remove_session(session_id, base_version=base_version, op_id=str(op_id), actor=actor)
    after = repo.get_session(session_id)
    return Result("applied") if after is None else Result("conflict", view(after))
