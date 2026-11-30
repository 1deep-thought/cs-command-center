"""Discovery session endpoints for Delphina staff (behind require_delphina). Anyone at
Delphina can see and change a session. Participants from the customer's side get their own
routes with the Run slice; nothing here is open to them."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from fastapi.responses import JSONResponse

from api._lib.auth import require_delphina
from api._lib.auth_core import Principal
from api._lib.discovery import (
    Result,
    SessionCreate,
    SessionListItem,
    SessionPatch,
    SessionView,
    create_session,
    list_item,
    patch_session,
    remove_session,
    view,
)
from api._lib.discovery_live import ChoiceIn, OutcomeResult, RatingIn, RunControl, control, set_choice, set_rating
from api._lib.pov_bigquery import CREDENTIALS_ENV
from api.pov_routes import get_staff_check

router = APIRouter(prefix="/api/py/discovery", tags=["discovery"], dependencies=[Depends(require_delphina)])

Staff = Annotated[Principal, Depends(require_delphina)]
SessionId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,64}$")]  # a UUID


def get_discovery_repo() -> Any:
    """Overridden in tests. Fails closed with 503 when the store is not configured."""
    if not os.environ.get(CREDENTIALS_ENV):
        raise HTTPException(status_code=503, detail="pov_store_not_configured")
    from api._lib.discovery_repo import BigQueryDiscoveryRepo  # lazy: importing the app never needs BigQuery

    return BigQueryDiscoveryRepo()


Repo = Annotated[Any, Depends(get_discovery_repo)]
StaffCheck = Annotated[Callable[[str], bool], Depends(get_staff_check)]


def _respond(result: Result, *, success: int = 200):
    if result.kind == "not_found":
        raise HTTPException(status_code=404, detail="session_not_found")
    if result.kind == "invalid":
        raise HTTPException(status_code=422, detail=result.code)
    if result.kind == "conflict":
        current = result.session.model_dump(mode="json") if result.session else None
        return JSONResponse(status_code=409, content={"code": "version_conflict", "current": current})
    if result.session is None:
        return Response(status_code=204)
    return JSONResponse(status_code=success, content=result.session.model_dump(mode="json"))


@router.get("", response_model=list[SessionListItem])
def list_all(repo: Repo):
    return [list_item(row) for row in repo.list_sessions()]


@router.post("", response_model=SessionView, status_code=201)
def create(body: SessionCreate, staff: Staff, repo: Repo):
    def prospect_of(pov_id: str) -> str | None:
        pov = repo.get(pov_id)  # the PoV read every PoV route uses
        return pov.prospect_name if pov is not None else None

    return _respond(create_session(repo, body, staff.email, prospect_of=prospect_of), success=201)


@router.get("/{session_id}", response_model=SessionView)
def read(session_id: SessionId, repo: Repo):
    row = repo.get_session(session_id)
    if row is None:
        raise HTTPException(status_code=404, detail="session_not_found")
    return view(row)


@router.patch("/{session_id}", response_model=SessionView)
def change(session_id: SessionId, body: SessionPatch, staff: Staff, repo: Repo, is_staff: StaffCheck):
    return _respond(patch_session(repo, session_id, body, staff.email, is_staff=is_staff))


@router.delete("/{session_id}", status_code=204)
def remove(
    session_id: SessionId, staff: Staff, repo: Repo,
    base_version: Annotated[int, Query(ge=1)], op_id: Annotated[UUID, Query()],
):
    return _respond(remove_session(repo, session_id, base_version=base_version, op_id=op_id, actor=staff.email))


@router.post("/{session_id}/run", status_code=204)
def run(session_id: SessionId, body: RunControl, staff: Staff, repo: Repo):
    """Start the session, move everyone to a step, end it or carry on. Anyone at Delphina.
    409 "version_conflict" when someone else moved it first; 422 "already_started" |
    "not_running" | "not_finished"."""
    result = control(repo, session_id, body, staff.email, now=lambda: datetime.now(UTC))
    if result.kind == "not_found":
        raise HTTPException(status_code=404, detail="session_not_found")
    if result.kind == "invalid":
        raise HTTPException(status_code=422, detail=result.code)
    if result.kind == "conflict":
        raise HTTPException(status_code=409, detail="version_conflict")
    return Response(status_code=204)


def _outcome(result: OutcomeResult) -> Response:
    if result == "applied":
        return Response(status_code=204)
    if result == "not_found":
        raise HTTPException(status_code=404, detail="session_not_found")
    if result == "busy":  # others kept saving in between, three times over
        raise HTTPException(status_code=409, detail="busy")
    raise HTTPException(status_code=422, detail=result)


@router.post("/{session_id}/ideas/{note_id}/rating", status_code=204)
def rate(session_id: SessionId, note_id: UUID, body: RatingIn, staff: Staff, repo: Repo):
    """Place a use case on the 2x2 (value and effort, Low or High). Anyone at Delphina.
    422 "not_an_idea" (only points from the Green hat are use cases) | "not_started"."""
    return _outcome(set_rating(repo, session_id, str(note_id), body, staff.email))


@router.post("/{session_id}/ideas/{note_id}/choice", status_code=204)
def choose(session_id: SessionId, note_id: UUID, body: ChoiceIn, staff: Staff, repo: Repo):
    """Take a use case forward (with an owner and next step), or drop it from that list.
    422 "not_an_idea" | "not_started" | "too_many"."""
    return _outcome(set_choice(repo, session_id, str(note_id), body, staff.email))
