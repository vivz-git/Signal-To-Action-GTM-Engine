"""RoutingAction review queue endpoints: list, detail, approve, and dismiss."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.common import PaginatedResponse
from app.schemas.routing import (
    ActionPriority,
    ReviewStatus,
    RoutingActionOut,
    RoutingActionReviewRequest,
    RoutingActionRouteRequest,
)
from app.services.accounts import AccountNotFoundError
from app.services.routing_actions import (
    InsufficientEvidenceSafeguardError,
    InvalidReviewTransitionError,
    InvalidRoutingStateError,
    RoutingActionNotFoundError,
    approve_routing_action,
    dismiss_routing_action,
    get_routing_action,
    list_routing_actions,
    route_approved_action,
)

router = APIRouter(prefix="/api/routing-actions", tags=["routing-actions"])


@router.get("", response_model=PaginatedResponse[RoutingActionOut])
def list_routing_actions_endpoint(
    db: Annotated[Session, Depends(get_db)],
    review_status: ReviewStatus | None = None,
    priority: ActionPriority | None = None,
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    recommended_action: str | None = Query(default=None, max_length=120),
    search: str | None = Query(default=None, max_length=200),
    sort_by: Literal["created_at", "priority"] = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedResponse[RoutingActionOut]:
    """List GTM routing actions with filters, search, sorting, and pagination."""
    return list_routing_actions(
        db,
        review_status=review_status,
        priority=priority,
        account_id=account_id,
        recommended_action=recommended_action,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/{action_id}", response_model=RoutingActionOut)
def get_routing_action_endpoint(
    action_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> RoutingActionOut:
    """Return details for a single RoutingAction."""
    try:
        return get_routing_action(db, action_id)
    except RoutingActionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{action_id}/approve", response_model=RoutingActionOut)
def approve_routing_action_endpoint(
    action_id: uuid.UUID,
    payload: RoutingActionReviewRequest,
    db: Annotated[Session, Depends(get_db)],
) -> RoutingActionOut:
    """Approve a pending_review RoutingAction (human review state transition only)."""
    try:
        return approve_routing_action(db, action_id, payload)
    except RoutingActionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidReviewTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{action_id}/dismiss", response_model=RoutingActionOut)
def dismiss_routing_action_endpoint(
    action_id: uuid.UUID,
    payload: RoutingActionReviewRequest,
    db: Annotated[Session, Depends(get_db)],
) -> RoutingActionOut:
    """Dismiss a pending_review RoutingAction."""
    try:
        return dismiss_routing_action(db, action_id, payload)
    except RoutingActionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidReviewTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{action_id}/route", response_model=RoutingActionOut)
def route_routing_action_endpoint(
    action_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    payload: RoutingActionRouteRequest | None = None,
) -> RoutingActionOut:
    """Deterministically route or reroute an approved RoutingAction."""
    try:
        return route_approved_action(db, action_id, payload)
    except (RoutingActionNotFoundError, AccountNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (InvalidRoutingStateError, InsufficientEvidenceSafeguardError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
