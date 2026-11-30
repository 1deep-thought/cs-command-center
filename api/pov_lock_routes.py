"""Readiness (the six lock checks) and status moves for Delphina staff."""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from fastapi.responses import JSONResponse

from api._lib.auth import require_delphina
from api._lib.auth_core import Principal
from api._lib.pov_access import editor_of
from api._lib.pov_bigquery import CREDENTIALS_ENV
from api._lib.pov_readout import READOUT_STATUSES, ReadoutSummary, summarize
from api._lib.pov_readout_model import writer
from api._lib.pov_items import PlanView
from api._lib.pov_lock_service import (
    LockRepo,
    TransitionResult,
    get_plan,
    get_readiness,
    record_sponsor_agreement,
    transition,
)
from api._lib.pov_models import (
    NotReady,
    PovOwnerView,
    Readiness,
    SponsorAgreementIn,
    TransitionConflict,
    TransitionIn,
)

router = APIRouter(prefix="/api/py/pov", tags=["pov-lock"], dependencies=[Depends(require_delphina)])

Staff = Annotated[Principal, Depends(require_delphina)]
PovId = Annotated[str, Path(min_length=1, max_length=64)]

CONFLICT_TEXT = {
    "invalid_transition": "The plan is not in a status this starts from.",
    "version_conflict": "The plan changed at the same moment. Check readiness and try again.",
}


def get_lock_repo() -> LockRepo:
    """Overridden in tests. Fails closed with 503 when the PoV store is not configured."""
    if not os.environ.get(CREDENTIALS_ENV):
        raise HTTPException(status_code=503, detail="pov_store_not_configured")
    from api._lib.pov_lock_repo import BigQueryLockRepo  # lazy: importing the app never needs BigQuery

    return BigQueryLockRepo()


Repo = Annotated[LockRepo, Depends(get_lock_repo)]
# Changing a plan: an admin, or its assigned Account Executive or Solution Engineer.
Editor = Annotated[Principal, Depends(editor_of(get_lock_repo))]


@router.get("/{pov_id}/readiness", response_model=Readiness)
def read_readiness(pov_id: PovId, staff: Staff, repo: Repo) -> Readiness:
    state = get_readiness(repo, pov_id, staff.email, staff.is_admin)
    if state is None:
        raise HTTPException(status_code=404, detail="pov_not_found")
    return state


@router.get("/{pov_id}/plan", response_model=PlanView)
def read_plan(pov_id: PovId, staff: Staff, repo: Repo):
    plan = get_plan(repo, pov_id, staff.email, staff.is_admin)
    if plan is None:
        raise HTTPException(status_code=404, detail="pov_not_found")
    return plan


def get_summary_writer():
    """The language model behind the readout summary, or None when it is not set up.
    Overridden in tests, so they never call out."""
    return writer()


def _readout_plan(repo: LockRepo, pov_id: str, staff: Principal) -> dict[str, object]:
    plan = get_plan(repo, pov_id, staff.email, staff.is_admin)
    if plan is None:
        raise HTTPException(status_code=404, detail="pov_not_found")
    if plan["pov"].status not in READOUT_STATUSES:  # type: ignore[union-attr]
        raise HTTPException(status_code=409, detail="not_locked")
    return plan


@router.get("/{pov_id}/readout-summary", response_model=ReadoutSummary)
def read_readout_summary(pov_id: PovId, staff: Staff, repo: Repo):
    """The short summary at the top of the readout, as the plain template: free, for anyone at
    Delphina who can read the plan. Only once the plan is locked."""
    return summarize(_readout_plan(repo, pov_id, staff), None)


@router.post("/{pov_id}/readout-summary", response_model=ReadoutSummary)
def write_readout_summary(pov_id: PovId, staff: Editor, repo: Repo, write: Annotated[object, Depends(get_summary_writer)]):
    """The same summary written up by the language model (each call costs money, so it is for
    the people who may change the plan, and only when they ask). The model never states the
    decision; its text is used only if it sticks to the plan's facts, else the template comes back."""
    return summarize(_readout_plan(repo, pov_id, staff), write)  # type: ignore[arg-type]


def _refusal(result: TransitionResult):
    """Shared error mapping. Returns a response for 409/422 bodies, raises for 403/404, None on success."""
    if result.kind == "not_found":
        raise HTTPException(status_code=404, detail="pov_not_found")
    if result.kind == "forbidden":
        raise HTTPException(status_code=403, detail="not_assigned")
    if result.kind == "invalid":
        raise HTTPException(status_code=422, detail=result.code)
    if result.kind == "not_ready":
        assert result.readiness is not None
        body = NotReady(detail="not_ready", readiness=result.readiness)
        return JSONResponse(status_code=422, content=body.model_dump(mode="json"))
    if result.kind in ("invalid_transition", "conflict"):
        assert result.pov is not None
        code = "invalid_transition" if result.kind == "invalid_transition" else "version_conflict"
        conflict = TransitionConflict(code=code, message=CONFLICT_TEXT[code], current=result.pov)
        return JSONResponse(status_code=409, content=conflict.model_dump(mode="json"))
    return None


@router.post(
    "/{pov_id}/transitions",
    response_model=PovOwnerView,
    responses={409: {"model": TransitionConflict}, 422: {"model": NotReady}},
)
def move(pov_id: PovId, body: TransitionIn, staff: Editor, repo: Repo):
    result = transition(repo, pov_id, body, staff.email, may_act=True, is_admin=staff.is_admin)
    return _refusal(result) or result.pov


@router.post(
    "/{pov_id}/sponsor-agreement",
    response_model=Readiness,
    responses={409: {"model": TransitionConflict}, 422: {"model": NotReady}},
)
def record_agreement(pov_id: PovId, body: SponsorAgreementIn, staff: Editor, repo: Repo):
    """Stand-in: the owner records the Sponsor's agreement. Needs status 'collaborating' and the other
    five checks passing. Returns readiness, which is 6 of 6 until the plan is edited again."""
    result = record_sponsor_agreement(repo, pov_id, body.op_id, staff.email, may_act=True, is_admin=staff.is_admin)
    return _refusal(result) or result.readiness
