"""Routes for prospects: people from a customer's side who were invited to a PoV.

This is the ONLY router a prospect can use. Every other router sits behind `require_delphina`,
which turns prospects away, so nothing is opened to them by accident: a route is theirs only if
it is written here. Each route about a PoV first checks that the caller is on that PoV
(`on_pov`); a PoV they are not on does not exist as far as they can tell (404).

What they see and may change is decided in api/_lib/pov_guest.py.
"""

from __future__ import annotations

import os
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from api._lib.auth import require_user
from api._lib.auth_core import Principal
from api._lib.pov_bigquery import CREDENTIALS_ENV
from api._lib.pov_guest import (
    _CRITERION,
    _PAIN,
    GuestCriterion,
    GuestCriterionCreate,
    GuestCriterionPatch,
    GuestPainPoint,
    GuestPainPointCreate,
    GuestPainPointPatch,
    GuestPlan,
    GuestPovListItem,
    Me,
    _mine,
    _pick,
    guest_plan,
)
from api._lib.pov_item_service import ItemResult, create_item, delete_item, patch_item
from api._lib.pov_item_specs import CRITERION, PAIN_POINT, ItemSpec
from api._lib.pov_lock_service import get_plan
from api._lib.pov_votes import VoteIn, cast

router = APIRouter(prefix="/api/py/guest", tags=["guest"], dependencies=[Depends(require_user)])

User = Annotated[Principal, Depends(require_user)]
PovId = Annotated[str, Path(min_length=1, max_length=64)]
ItemId = Annotated[str, Path(min_length=1, max_length=64)]


def get_guest_repo() -> Any:
    """Overridden in tests. Fails closed with 503 when the PoV store is not configured."""
    if not os.environ.get(CREDENTIALS_ENV):
        raise HTTPException(status_code=503, detail="pov_store_not_configured")
    from api._lib.pov_lock_repo import BigQueryLockRepo  # lazy: importing the app never needs BigQuery

    return BigQueryLockRepo()


Repo = Annotated[Any, Depends(get_guest_repo)]


def on_pov(pov_id: PovId, user: User, repo: Repo) -> dict[str, Any]:
    """The caller's place on this PoV: {pov_id, stakeholder_id, name, status}. 404 for anyone
    who is not an invited prospect on it, Delphina staff included (they use the staff routes)."""
    place = repo.guest_access(pov_id, user.email) if user.kind == "prospect" else None
    if place is None:
        raise HTTPException(status_code=404, detail="pov_not_found")
    return place


on_pov.guards_guest_pov = True  # type: ignore[attr-defined]  # what the route-coverage test looks for
Place = Annotated[dict[str, Any], Depends(on_pov)]

_SHAPES: dict[str, tuple[type, tuple[str, ...]]] = {
    PAIN_POINT.kind: (GuestPainPoint, _PAIN),
    CRITERION.kind: (GuestCriterion, _CRITERION),
}


def _view(spec: ItemSpec, item: dict[str, Any], email: str) -> dict[str, Any]:
    """An item as a prospect may see it: the same field list as in the plan."""
    model, fields = _SHAPES[spec.kind]
    extra = {"verified": item.get("verified_at") is not None} if spec is PAIN_POINT else {}
    return model(**_pick(item, fields), **extra, mine=_mine(item, email)).model_dump(mode="json")


def _respond(spec: ItemSpec, result: ItemResult, email: str, *, success: int = 200):
    if result.kind == "not_found":
        raise HTTPException(status_code=404, detail="not_found")
    if result.kind == "invalid":
        raise HTTPException(status_code=422, detail=result.code)
    if result.kind == "applied":
        if result.item is None:
            return Response(status_code=204)
        return JSONResponse(status_code=success, content=_view(spec, result.item, email))
    code = {"conflict": "version_conflict", "frozen": "plan_frozen", "limit": "limit_reached", "duplicate": "duplicate_kind"}[result.kind]
    current = _view(spec, result.item, email) if result.item else None
    return JSONResponse(status_code=409, content={"code": code, "current": current})


@router.get("/me", response_model=Me)
def me(user: User):
    """Who is signed in and what kind of user they are. The pages use it to pick a view."""
    return Me(email=user.email, kind=user.kind, is_admin=user.is_admin)


@router.get("/povs", response_model=list[GuestPovListItem])
def my_povs(user: User, repo: Repo):
    if user.kind != "prospect":
        return []
    return repo.guest_povs(user.email)


@router.get("/povs/{pov_id}/plan", response_model=GuestPlan)
def plan(pov_id: PovId, user: User, repo: Repo, place: Place):
    full = get_plan(repo, pov_id, user.email)
    if full is None:
        raise HTTPException(status_code=404, detail="pov_not_found")
    return guest_plan(full, email=user.email, stakeholder_id=str(place["stakeholder_id"]))


def _checked(build: Any) -> Any:
    """The body as the staff model the shared rules work on. The staff models are stricter than
    the guest ones (a title cannot be null, a value needs low and high): what they refuse is a
    bad request (422), never a server error."""
    try:
        return build()
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="invalid_request") from exc


VALUE_FIELDS = frozenset({"value_low_minor", "value_high_minor", "value_basis"})


@router.post("/povs/{pov_id}/pain-points", status_code=201)
def add_pain_point(pov_id: PovId, body: GuestPainPointCreate, user: User, repo: Repo, place: Place):
    data = _checked(lambda: body.as_staff(raised_by=str(place["name"])[:120]))  # "Raised by" is a name, shown on the plan
    return _respond(PAIN_POINT, create_item(repo, PAIN_POINT, pov_id, data, user.email, actor_kind="prospect"), user.email, success=201)


@router.patch("/povs/{pov_id}/pain-points/{item_id}")
def change_pain_point(pov_id: PovId, item_id: ItemId, body: GuestPainPointPatch, user: User, repo: Repo, place: Place):
    data = _checked(body.as_staff)
    if body.model_fields_set & VALUE_FIELDS:
        # Changing a figure voids its verification, and verifying is Delphina's: once Delphina
        # has verified a value, a prospect asks them to change it.
        current = repo.get_item(PAIN_POINT, pov_id, item_id)
        if current is not None and current.get("value_source") == "verified":
            raise HTTPException(status_code=422, detail="value_is_verified")
    result = patch_item(repo, PAIN_POINT, pov_id, item_id, data, user.email, actor_kind="prospect")
    return _respond(PAIN_POINT, result, user.email)


@router.post("/povs/{pov_id}/criteria", status_code=201)
def add_criterion(pov_id: PovId, body: GuestCriterionCreate, user: User, repo: Repo, place: Place):
    result = create_item(repo, CRITERION, pov_id, _checked(body.as_staff), user.email, actor_kind="prospect")
    return _respond(CRITERION, result, user.email, success=201)


@router.patch("/povs/{pov_id}/criteria/{item_id}")
def change_criterion(pov_id: PovId, item_id: ItemId, body: GuestCriterionPatch, user: User, repo: Repo, place: Place):
    result = patch_item(repo, CRITERION, pov_id, item_id, _checked(body.as_staff), user.email, actor_kind="prospect")
    return _respond(CRITERION, result, user.email)


def _remove(spec: ItemSpec, pov_id: str, item_id: str, base_version: int, op_id: UUID, user: Principal, repo: Any):
    # A prospect removes only what they added themselves; the rest is for Delphina to tidy.
    current = repo.get_item(spec, pov_id, item_id)
    if current is None:
        raise HTTPException(status_code=404, detail="not_found")
    if not _mine(current, user.email):
        raise HTTPException(status_code=403, detail="not_yours")
    result = delete_item(repo, spec, pov_id, item_id, base_version=base_version, op_id=op_id, actor=user.email, actor_kind="prospect")
    return _respond(spec, result, user.email)


@router.delete("/povs/{pov_id}/pain-points/{item_id}")
def remove_pain_point(
    pov_id: PovId, item_id: ItemId, user: User, repo: Repo, place: Place,
    base_version: Annotated[int, Query(ge=1)], op_id: Annotated[UUID, Query()],
):
    return _remove(PAIN_POINT, pov_id, item_id, base_version, op_id, user, repo)


@router.delete("/povs/{pov_id}/criteria/{item_id}")
def remove_criterion(
    pov_id: PovId, item_id: ItemId, user: User, repo: Repo, place: Place,
    base_version: Annotated[int, Query(ge=1)], op_id: Annotated[UUID, Query()],
):
    return _remove(CRITERION, pov_id, item_id, base_version, op_id, user, repo)


# ---- votes on success criteria: importance while the plan is being agreed, outcome once locked


@router.post("/povs/{pov_id}/criteria/{item_id}/vote", status_code=204)
def vote(pov_id: PovId, item_id: ItemId, body: VoteIn, user: User, repo: Repo, place: Place):
    """This member's vote on one criterion (value null takes it back). 409 "voting_closed" when
    that kind of vote is not open in the plan's status."""
    result = cast(
        status=str(place["status"]),
        criterion=repo.get_item(CRITERION, pov_id, item_id),
        body=body,
        write=lambda value: repo.write_vote(pov_id=pov_id, criterion_id=item_id, email=user.email, kind=body.kind, value=value),
    )
    if result == "not_found":
        raise HTTPException(status_code=404, detail="not_found")
    if result == "closed":
        return JSONResponse(status_code=409, content={"code": "voting_closed", "current": None})
    return Response(status_code=204)
