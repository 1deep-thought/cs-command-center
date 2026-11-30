"""Pain point, stakeholder and criterion endpoints (Delphina staff).

No `from __future__ import annotations` here on purpose: the routes are built in a loop
from per-kind models, and FastAPI needs those annotations as real objects.
"""

import logging
import os
from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import JSONResponse, Response

from api._lib.auth import require_delphina
from api._lib.auth_core import Principal
from api._lib.pov_access import editor_of
from api._lib.pov_bigquery import CREDENTIALS_ENV
from api._lib.pov_item_service import ItemRepo, ItemResult, create_item, delete_item, list_items, patch_item
from api._lib.pov_guest import AccessIn, invite, invited_stakeholders
from api._lib.pov_item_specs import SPECS, STAKEHOLDER, ItemSpec
from api._lib.pov_items import CriterionLinkIn, CriterionLinkView, ItemConflict
from api._lib.pov_link_service import LinkRepo, change_link, list_links
from api.pov_routes import get_staff_check

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/py/pov", tags=["pov-items"], dependencies=[Depends(require_delphina)])

Staff = Annotated[Principal, Depends(require_delphina)]
PovId = Annotated[str, Path(min_length=1, max_length=64)]
ItemId = Annotated[str, Path(min_length=1, max_length=64)]

CONFLICT_TEXT = {
    "version_conflict": "Someone else changed this first.",
    "plan_frozen": "The plan is locked.",
    "limit_reached": "This plan is at its limit for this kind of item.",
    "duplicate_kind": "This plan already has one of these.",
}


def get_item_repo() -> ItemRepo:
    """Overridden in tests. Fails closed with 503 when the PoV store is not configured."""
    if not os.environ.get(CREDENTIALS_ENV):
        raise HTTPException(status_code=503, detail="pov_store_not_configured")
    from api._lib.pov_item_repo import BigQueryItemRepo  # lazy: importing the app never needs BigQuery

    return BigQueryItemRepo()


Repo = Annotated[ItemRepo, Depends(get_item_repo)]
LinkRepoDep = Annotated[LinkRepo, Depends(get_item_repo)]  # the BigQuery repo implements both
# Changing a plan: an admin, or its assigned Account Executive or Solution Engineer.
Editor = Annotated[Principal, Depends(editor_of(get_item_repo))]
StaffCheck = Annotated[Callable[[str], bool], Depends(get_staff_check)]


def _respond(spec: ItemSpec, result: ItemResult, *, success: int = 200):
    """Map a service result to HTTP. Returns the item (or 204) on success, raises/returns errors otherwise."""
    view = lambda item: spec.view(**item).model_dump(mode="json")  # noqa: E731
    if result.kind == "not_found":
        raise HTTPException(status_code=404, detail="not_found")
    if result.kind == "invalid":
        raise HTTPException(status_code=422, detail=result.code)
    if result.kind == "applied":
        if result.item is None:
            return Response(status_code=204)
        return JSONResponse(status_code=success, content=view(result.item))
    code = {
        "conflict": "version_conflict",
        "frozen": "plan_frozen",
        "limit": "limit_reached",
        "duplicate": "duplicate_kind",
    }[result.kind]
    body = ItemConflict(
        code=code,
        message=CONFLICT_TEXT[code],
        current=view(result.item) if result.item else None,
    )
    return JSONResponse(status_code=409, content=body.model_dump(mode="json"))


def _register(spec: ItemSpec) -> None:
    Create, Patch, View = spec.create, spec.patch, spec.view
    base = f"/{{pov_id}}/{spec.segment}"
    conflict = {409: {"model": ItemConflict}}

    @router.get(base, response_model=list[View], name=f"list_{spec.kind}")
    def list_all(pov_id: PovId, repo: Repo):
        items = list_items(repo, spec, pov_id)
        if items is None:
            raise HTTPException(status_code=404, detail="pov_not_found")
        return items

    @router.post(base, response_model=View, status_code=201, responses=conflict, name=f"create_{spec.kind}")
    def create(pov_id: PovId, body: Create, staff: Editor, repo: Repo):
        return _respond(spec, create_item(repo, spec, pov_id, body, staff.email), success=201)

    @router.patch(base + "/{item_id}", response_model=View, responses=conflict, name=f"update_{spec.kind}")
    def update(pov_id: PovId, item_id: ItemId, body: Patch, staff: Editor, repo: Repo):
        return _respond(spec, patch_item(repo, spec, pov_id, item_id, body, staff.email))

    @router.delete(base + "/{item_id}", status_code=204, responses=conflict, name=f"delete_{spec.kind}")
    def remove(
        pov_id: PovId,
        item_id: ItemId,
        staff: Editor,
        repo: Repo,
        base_version: Annotated[int, Query(ge=1)],
        op_id: Annotated[UUID, Query()],
    ):
        result = delete_item(repo, spec, pov_id, item_id, base_version=base_version, op_id=op_id, actor=staff.email)
        return _respond(spec, result)


for _spec in SPECS:
    _register(_spec)


# ---- who can sign in: inviting a stakeholder as a prospect user, and taking that away

ACCESS = "/{pov_id}/stakeholders/{item_id}/access"


@router.post(ACCESS, status_code=204, name="grant_stakeholder_access")
def grant_access(pov_id: PovId, item_id: ItemId, body: AccessIn, staff: Editor, repo: Repo, is_staff: StaffCheck):
    """Let this stakeholder sign in to the plan with the email on their row. They can then
    edit pain points and success criteria and vote; nothing else. Needs an email, an active
    stakeholder, and an address that is not Delphina staff."""
    stakeholder = repo.get_item(STAKEHOLDER, pov_id, item_id)
    state = repo.team(pov_id) or {}  # type: ignore[attr-defined]
    live = invited_stakeholders(list(state.get("members") or []), [stakeholder] if stakeholder else [])
    result = invite(
        stakeholder=stakeholder,
        already_invited=item_id in live,
        is_staff=is_staff,
        write=lambda email: repo.write_access(  # type: ignore[attr-defined]
            pov_id=pov_id, stakeholder_id=item_id, email=email, actor=staff.email, op_id=str(body.op_id)
        ),
    )
    if result.kind == "not_found":
        raise HTTPException(status_code=404, detail="not_found")
    if result.kind == "invalid":
        raise HTTPException(status_code=422, detail=result.code)
    return Response(status_code=204)


@router.delete(ACCESS, status_code=204, name="revoke_stakeholder_access")
def revoke_access(pov_id: PovId, item_id: ItemId, staff: Editor, repo: Repo, op_id: Annotated[UUID, Query()]):
    """Take the stakeholder's sign-in away. Safe to repeat; what they wrote stays on the plan."""
    if repo.get_item(STAKEHOLDER, pov_id, item_id) is None:
        raise HTTPException(status_code=404, detail="not_found")
    repo.write_access(pov_id=pov_id, stakeholder_id=item_id, email=None, actor=staff.email, op_id=str(op_id))  # type: ignore[attr-defined]
    return Response(status_code=204)


# ---- criterion <-> pain point links (a set: adding or removing twice is fine)

LINKS = "/{pov_id}/criteria/{criterion_id}/pain-points"
LinkConflict = {409: {"model": ItemConflict}}


def _link_view(link: dict[str, object]) -> dict[str, object]:
    return CriterionLinkView(**link).model_dump(mode="json")  # type: ignore[arg-type]


@router.get("/{pov_id}/criterion-links", response_model=list[CriterionLinkView], name="list_criterion_links")
def list_criterion_links(pov_id: PovId, repo: LinkRepoDep):
    links = list_links(repo, pov_id)
    if links is None:
        raise HTTPException(status_code=404, detail="pov_not_found")
    return links


@router.post(LINKS, response_model=CriterionLinkView, status_code=201, responses=LinkConflict, name="add_criterion_link")
def add_criterion_link(pov_id: PovId, criterion_id: ItemId, body: CriterionLinkIn, staff: Editor, repo: LinkRepoDep):
    result = change_link(repo, "add", pov_id, criterion_id, body.pain_point_id, body.op_id, staff.email)
    return _link_response(result, success=201)


@router.delete(LINKS + "/{pain_point_id}", status_code=204, responses=LinkConflict, name="remove_criterion_link")
def remove_criterion_link(
    pov_id: PovId,
    criterion_id: ItemId,
    pain_point_id: ItemId,
    staff: Editor,
    repo: LinkRepoDep,
    op_id: Annotated[UUID, Query()],
):
    result = change_link(repo, "remove", pov_id, criterion_id, pain_point_id, op_id, staff.email)
    return _link_response(result)


def _link_response(result: ItemResult, *, success: int = 200):
    if result.kind == "not_found":
        raise HTTPException(status_code=404, detail="not_found")
    if result.kind == "applied":
        if result.item is None:
            return Response(status_code=204)
        return JSONResponse(status_code=success, content=_link_view(result.item))
    body = ItemConflict(code="plan_frozen", message=CONFLICT_TEXT["plan_frozen"], current=None)
    return JSONResponse(status_code=409, content=body.model_dump(mode="json"))
