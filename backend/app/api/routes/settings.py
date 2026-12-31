"""Settings endpoints for ICP profile and deterministic scoring configuration."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.settings import (
    ICPProfileConfig,
    ICPProfileResponse,
    RoutingRulesConfig,
    RoutingRulesResponse,
    ScoringConfig,
    ScoringConfigResponse,
)
from app.services.settings import (
    get_icp_profile,
    get_routing_rules,
    get_scoring_config,
    update_icp_profile,
    update_routing_rules,
    update_scoring_config,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/icp", response_model=ICPProfileResponse)
def get_icp_profile_endpoint(
    db: Annotated[Session, Depends(get_db)],
) -> ICPProfileResponse:
    """Get persisted ICP profile configuration."""
    return get_icp_profile(db)


@router.put("/icp", response_model=ICPProfileResponse)
def update_icp_profile_endpoint(
    payload: ICPProfileConfig,
    db: Annotated[Session, Depends(get_db)],
) -> ICPProfileResponse:
    """Update persisted ICP profile configuration."""
    return update_icp_profile(db, payload)


@router.get("/scoring", response_model=ScoringConfigResponse)
def get_scoring_config_endpoint(
    db: Annotated[Session, Depends(get_db)],
) -> ScoringConfigResponse:
    """Get persisted deterministic scoring configuration."""
    return get_scoring_config(db)


@router.put("/scoring", response_model=ScoringConfigResponse)
def update_scoring_config_endpoint(
    payload: ScoringConfig,
    db: Annotated[Session, Depends(get_db)],
) -> ScoringConfigResponse:
    """Update persisted deterministic scoring configuration."""
    return update_scoring_config(db, payload)


@router.get("/routing", response_model=RoutingRulesResponse)
def get_routing_rules_endpoint(
    db: Annotated[Session, Depends(get_db)],
) -> RoutingRulesResponse:
    """Get persisted deterministic GTM routing rules configuration."""
    return get_routing_rules(db)


@router.put("/routing", response_model=RoutingRulesResponse)
def update_routing_rules_endpoint(
    payload: RoutingRulesConfig,
    db: Annotated[Session, Depends(get_db)],
) -> RoutingRulesResponse:
    """Update persisted deterministic GTM routing rules configuration."""
    return update_routing_rules(db, payload)
