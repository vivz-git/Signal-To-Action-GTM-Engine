"""WorkspaceSetting persistence for ICP profile and scoring configuration."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.operations import WorkspaceSetting
from app.schemas.settings import (
    ICPProfileConfig,
    ICPProfileResponse,
    RoutingRulesConfig,
    RoutingRulesResponse,
    ScoringConfig,
    ScoringConfigResponse,
)
from app.services.audit import record_audit_log

ICP_SETTING_KEY = "icp_profile"
SCORING_SETTING_KEY = "scoring_config"
ROUTING_RULES_SETTING_KEY = "routing_rules"


def _get_or_init_setting(
    db: Session,
    *,
    key: str,
    default_payload: dict[str, Any],
) -> WorkspaceSetting:
    """Fetch a WorkspaceSetting row, concurrency-safely seeding defaults if absent."""
    row = db.get(WorkspaceSetting, key)
    if row is None:
        stmt = (
            pg_insert(WorkspaceSetting)
            .values(
                key=key,
                value_json=default_payload,
                updated_at=datetime.now(UTC),
            )
            .on_conflict_do_nothing(index_elements=["key"])
        )
        db.execute(stmt)
        db.commit()
        row = db.get(WorkspaceSetting, key)
        assert row is not None
    return row


def _upsert_setting(
    db: Session,
    *,
    key: str,
    serialized: dict[str, Any],
    event_type: str,
    actor: str,
) -> WorkspaceSetting:
    """Atomically upsert a setting and append its AuditLog event in one transaction."""
    now = datetime.now(UTC)
    stmt = (
        pg_insert(WorkspaceSetting)
        .values(key=key, value_json=serialized, updated_at=now)
        .on_conflict_do_update(
            index_elements=[WorkspaceSetting.key],
            set_={"value_json": serialized, "updated_at": now},
        )
        .returning(WorkspaceSetting)
    )
    row = db.scalars(stmt).one()

    record_audit_log(
        db,
        actor=actor,
        event_type=event_type,
        entity_type="workspace_setting",
        entity_id=key,
        details=serialized,
    )
    db.commit()
    db.refresh(row)
    return row


def get_icp_profile(db: Session) -> ICPProfileResponse:
    """Return current ICP profile configuration from PostgreSQL (seeding default if absent)."""
    default_cfg = ICPProfileConfig()
    row = _get_or_init_setting(
        db,
        key=ICP_SETTING_KEY,
        default_payload=default_cfg.model_dump(mode="json"),
    )
    return ICPProfileResponse(
        config=ICPProfileConfig.model_validate(row.value_json),
        updated_at=row.updated_at,
    )


def update_icp_profile(
    db: Session,
    payload: ICPProfileConfig,
    *,
    actor: str = "operator",
) -> ICPProfileResponse:
    """Persist validated ICP profile configuration and record an audit event."""
    row = _upsert_setting(
        db,
        key=ICP_SETTING_KEY,
        serialized=payload.model_dump(mode="json"),
        event_type="icp_profile_updated",
        actor=actor,
    )
    return ICPProfileResponse(
        config=ICPProfileConfig.model_validate(row.value_json),
        updated_at=row.updated_at,
    )


def get_scoring_config(db: Session) -> ScoringConfigResponse:
    """Return current deterministic scoring configuration from PostgreSQL."""
    default_cfg = ScoringConfig()
    row = _get_or_init_setting(
        db,
        key=SCORING_SETTING_KEY,
        default_payload=default_cfg.model_dump(mode="json"),
    )
    return ScoringConfigResponse(
        config=ScoringConfig.model_validate(row.value_json),
        updated_at=row.updated_at,
    )


def update_scoring_config(
    db: Session,
    payload: ScoringConfig,
    *,
    actor: str = "operator",
) -> ScoringConfigResponse:
    """Persist validated scoring configuration and record an audit event."""
    row = _upsert_setting(
        db,
        key=SCORING_SETTING_KEY,
        serialized=payload.model_dump(mode="json"),
        event_type="scoring_config_updated",
        actor=actor,
    )
    return ScoringConfigResponse(
        config=ScoringConfig.model_validate(row.value_json),
        updated_at=row.updated_at,
    )


def get_routing_rules(db: Session) -> RoutingRulesResponse:
    """Return current deterministic GTM routing rules from PostgreSQL (seeding default if absent)."""
    default_cfg = RoutingRulesConfig()
    row = _get_or_init_setting(
        db,
        key=ROUTING_RULES_SETTING_KEY,
        default_payload=default_cfg.model_dump(mode="json"),
    )
    return RoutingRulesResponse(
        config=RoutingRulesConfig.model_validate(row.value_json),
        updated_at=row.updated_at,
    )


def update_routing_rules(
    db: Session,
    payload: RoutingRulesConfig,
    *,
    actor: str = "operator",
) -> RoutingRulesResponse:
    """Atomically persist validated routing rules configuration and record an audit event."""
    row = _upsert_setting(
        db,
        key=ROUTING_RULES_SETTING_KEY,
        serialized=payload.model_dump(mode="json"),
        event_type="routing_rules_updated",
        actor=actor,
    )
    return RoutingRulesResponse(
        config=RoutingRulesConfig.model_validate(row.value_json),
        updated_at=row.updated_at,
    )
