"""CSV export endpoints for accounts, signals, research reports, and routing actions."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.routing import ActionPriority, ReviewStatus
from app.services.exports import (
    export_accounts_csv,
    export_research_reports_csv,
    export_routing_actions_csv,
    export_signals_csv,
)

router = APIRouter(prefix="/api/exports", tags=["exports"])


def _csv_download_response(content: bytes, filename: str) -> Response:
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/accounts.csv")
def export_accounts_csv_endpoint(
    db: Annotated[Session, Depends(get_db)],
    search: str | None = Query(default=None, max_length=200),
    industry: str | None = Query(default=None, max_length=120),
    country: str | None = Query(default=None, max_length=100),
    account_status: str | None = Query(default=None, max_length=50),
    min_employees: int | None = Query(default=None, ge=1),
    max_employees: int | None = Query(default=None, ge=1),
) -> Response:
    """Download matching target accounts as a formula-safe UTF-8 CSV."""
    payload = export_accounts_csv(
        db,
        search=search,
        industry=industry,
        country=country,
        account_status=account_status,
        min_employees=min_employees,
        max_employees=max_employees,
    )
    return _csv_download_response(payload, "accounts-export.csv")


@router.get("/signals.csv")
def export_signals_csv_endpoint(
    db: Annotated[Session, Depends(get_db)],
    search: str | None = Query(default=None, max_length=200),
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    signal_type: str | None = Query(default=None, max_length=100),
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    observed_from: Annotated[datetime | None, Query()] = None,
    observed_to: Annotated[datetime | None, Query()] = None,
    ingestion_source: str | None = Query(default=None, max_length=100),
) -> Response:
    """Download matching buying signals as a formula-safe UTF-8 CSV."""
    payload = export_signals_csv(
        db,
        search=search,
        account_id=account_id,
        signal_type=signal_type,
        min_confidence=min_confidence,
        observed_from=observed_from,
        observed_to=observed_to,
        ingestion_source=ingestion_source,
    )
    return _csv_download_response(payload, "signals-export.csv")


@router.get("/research-reports.csv")
def export_research_reports_csv_endpoint(
    db: Annotated[Session, Depends(get_db)],
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Literal["completed", "failed"] | None = None,
    insufficient_evidence: bool | None = None,
    provider_name: str | None = Query(default=None, max_length=50),
    search: str | None = Query(default=None, max_length=200),
) -> Response:
    """Download matching AI research reports as a formula-safe UTF-8 CSV."""
    payload = export_research_reports_csv(
        db,
        account_id=account_id,
        status=status,
        insufficient_evidence=insufficient_evidence,
        provider_name=provider_name,
        search=search,
    )
    return _csv_download_response(payload, "research-reports-export.csv")


@router.get("/routing-actions.csv")
def export_routing_actions_csv_endpoint(
    db: Annotated[Session, Depends(get_db)],
    review_status: ReviewStatus | None = None,
    priority: ActionPriority | None = None,
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    recommended_action: str | None = Query(default=None, max_length=120),
    recommended_owner: str | None = Query(default=None, max_length=255),
    routing_queue: str | None = Query(default=None, max_length=120),
    search: str | None = Query(default=None, max_length=200),
) -> Response:
    """Download matching GTM routing actions as a formula-safe UTF-8 CSV."""
    payload = export_routing_actions_csv(
        db,
        review_status=review_status,
        priority=priority,
        account_id=account_id,
        recommended_action=recommended_action,
        recommended_owner=recommended_owner,
        routing_queue=routing_queue,
        search=search,
    )
    return _csv_download_response(payload, "routing-actions-export.csv")
