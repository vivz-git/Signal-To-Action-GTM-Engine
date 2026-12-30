"""Database orchestration and transactional persistence for account scoring."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import desc, func, select, update
from sqlalchemy.orm import Session

from app.models.accounts import Account
from app.models.intelligence import AccountScore, Signal
from app.schemas.common import PaginatedResponse
from app.schemas.scoring import AccountScoreOut
from app.services.accounts import AccountNotFoundError
from app.services.audit import record_audit_log
from app.services.scoring import (
    AccountScoringInput,
    SignalScoringInput,
    score_account,
)
from app.services.settings import get_icp_profile, get_scoring_config


def score_and_persist_account(
    db: Session,
    account_id: uuid.UUID,
    *,
    evaluated_at: datetime | None = None,
    actor: str = "operator",
) -> AccountScoreOut:
    """Lock the account row, compute deterministic score, and persist atomically."""
    # Ensure default WorkspaceSetting rows exist before taking the account row lock.
    icp_config = get_icp_profile(db).config
    scoring_config = get_scoring_config(db).config

    account = db.scalar(
        select(Account).where(Account.id == account_id).with_for_update()
    )
    if account is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    signals = db.scalars(
        select(Signal)
        .where(Signal.account_id == account_id)
        .order_by(desc(Signal.observed_at), desc(Signal.created_at), Signal.id)
    ).all()

    eval_ts = evaluated_at or datetime.now(UTC)
    result = score_account(
        account=AccountScoringInput(
            account_id=account.id,
            company_name=account.company_name,
            industry=account.industry,
            employee_count=account.employee_count,
            country=account.country,
        ),
        signals=[
            SignalScoringInput(
                signal_id=s.id,
                signal_type=s.signal_type,
                confidence=s.confidence,
                observed_at=s.observed_at,
            )
            for s in signals
        ],
        icp_config=icp_config,
        scoring_config=scoring_config,
        evaluated_at=eval_ts,
    )

    # Mark prior current score historical, flush, then insert the new current score.
    db.execute(
        update(AccountScore)
        .where(AccountScore.account_id == account_id, AccountScore.is_current.is_(True))
        .values(is_current=False)
    )
    db.flush()

    score_row = AccountScore(
        account_id=account_id,
        total_score=result.total_score,
        icp_fit_score=result.icp_fit_score,
        signal_strength_score=result.signal_strength_score,
        recency_score=result.recency_score,
        priority_tier=result.priority_tier,
        weights_used=result.weights_used,
        reasons=result.reasons,
        formula_version=result.formula_version,
        config_snapshot=result.config_snapshot,
        input_snapshot=result.input_snapshot,
        is_current=True,
        scored_at=result.evaluated_at,
    )
    db.add(score_row)
    db.flush()

    record_audit_log(
        db,
        actor=actor,
        event_type="account_scored",
        entity_type="account_score",
        entity_id=str(score_row.id),
        account_id=account_id,
        details={
            "total_score": result.total_score,
            "priority_tier": result.priority_tier,
            "formula_version": result.formula_version,
            "icp_fit_score": result.icp_fit_score,
            "signal_strength_score": result.signal_strength_score,
            "recency_score": result.recency_score,
        },
    )
    db.commit()
    db.refresh(score_row)
    return AccountScoreOut.model_validate(score_row)


def list_account_scores(
    db: Session,
    account_id: uuid.UUID,
    *,
    page: int = 1,
    page_size: int = 20,
) -> PaginatedResponse[AccountScoreOut]:
    """Return paginated score history for an account, ordered newest first."""
    if db.get(Account, account_id) is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    total = (
        db.scalar(
            select(func.count(AccountScore.id)).where(AccountScore.account_id == account_id)
        )
        or 0
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    offset = (page - 1) * page_size

    rows = db.scalars(
        select(AccountScore)
        .where(AccountScore.account_id == account_id)
        .order_by(desc(AccountScore.scored_at), desc(AccountScore.id))
        .offset(offset)
        .limit(page_size)
    ).all()

    return PaginatedResponse[AccountScoreOut](
        items=[AccountScoreOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
