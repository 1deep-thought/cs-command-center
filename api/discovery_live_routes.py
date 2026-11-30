"""The live run of a discovery session: the routes everyone in the room uses, Delphina staff
and the session's participants alike. Behind require_user (staff, or someone invited to
something); each route then checks the caller's place in THIS session and answers 404 without
one. The hat controls are staff-only and live in discovery_routes.py."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Response

from api._lib.auth import require_user
from api._lib.auth_core import Principal
from api._lib.discovery_live import LiveView, MySession, NoteIn, Seat, add_note, live_view, my_session, seat
from api.discovery_routes import get_discovery_repo

router = APIRouter(prefix="/api/py/guest/discovery", tags=["discovery-live"], dependencies=[Depends(require_user)])

User = Annotated[Principal, Depends(require_user)]
Repo = Annotated[Any, Depends(get_discovery_repo)]
SessionId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


def in_session(session_id: SessionId, user: User, repo: Repo) -> tuple[dict[str, Any], Seat]:
    """The session as it is right now and the caller's place in it. 404 for anyone without one."""
    row = repo.live(session_id)
    who = seat(row, user.email, user.kind == "delphina") if row is not None else None
    if row is None or who is None:
        raise HTTPException(status_code=404, detail="session_not_found")
    return row, who


in_session.guards_discovery_session = True  # type: ignore[attr-defined]  # what the route-coverage test looks for
Room = Annotated[tuple[dict[str, Any], Seat], Depends(in_session)]


@router.get("", response_model=list[MySession])
def my_sessions(user: User, repo: Repo):
    """The sessions this person takes part in (for a participant's landing page). Staff use
    the staff list instead; they get an empty list here."""
    if user.kind == "delphina":
        return []
    return [my_session(row) for row in repo.participant_sessions(user.email)]


@router.get("/{session_id}/live", response_model=LiveView)
def live(room: Room):
    row, who = room
    return live_view(row, who)


@router.post("/{session_id}/notes", status_code=201)
def add(session_id: SessionId, body: NoteIn, room: Room, repo: Repo):
    """Add a point under the hat everyone is on. 409 "not_running" | "wrong_step" | "full"."""
    row, who = room
    result = add_note(row, who, body, lambda **note: repo.add_note(session_id=session_id, **note))
    if result != "applied":
        raise HTTPException(status_code=409, detail=result)
    return Response(status_code=201)


@router.delete("/{session_id}/notes/{note_id}", status_code=204)
def remove(session_id: SessionId, note_id: UUID, room: Room, repo: Repo):
    """Take a point off the board: your own, or any point for Delphina staff. Safe to repeat."""
    _, who = room
    repo.remove_note(session_id=session_id, note_id=str(note_id), email=who.email, own_only=not who.can_control)
    return Response(status_code=204)
