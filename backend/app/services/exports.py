"""Read-only CSV export services for accounts, signals, research reports, and routing actions."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.orm import Session

from app.models.accounts import Account, Contact
from app.models.intelligence import AccountScore, ResearchReport, RoutingAction, Signal
from app.schemas.routing import ActionPriority, ReviewStatus
from app.services.csv_utils import render_csv_document

ACCOUNT_EXPORT_HEADERS: tuple[str, ...] = (
    "account_id",
    "company_name",
    "raw_domain",
    "normalized_domain",
    "industry",
    "employee_count",
    "country",
    "website_url",
    "account_status",
    "current_total_score",
    "current_priority_tier",
    "signal_count",
    "contact_count",
    "created_at",
    "updated_at",
)

SIGNAL_EXPORT_HEADERS: tuple[str, ...] = (
    "signal_id",
    "account_id",
    "company_name",
    "normalized_domain",
    "signal_type",
    "observed_at",
    "source_url",
    "evidence_excerpt",
    "confidence",
    "ingestion_source",
    "dedupe_hash",
    "created_at",
)

RESEARCH_REPORT_EXPORT_HEADERS: tuple[str, ...] = (
    "report_id",
    "account_id",
    "company_name",
    "normalized_domain",
    "provider_name",
    "model_name",
    "status",
    "insufficient_evidence",
    "summary",
    "icp_relevance",
    "cited_signal_ids",
    "evidence_gaps",
    "suggested_next_actions",
    "error_message",
    "created_at",
)

ROUTING_ACTION_EXPORT_HEADERS: tuple[str, ...] = (
    "action_id",
    "account_id",
    "company_name",
    "normalized_domain",
    "research_report_id",
    "recommended_action",
    "priority",
    "recommended_owner",
    "routing_queue",
    "matched_rule",
    "rule_version",
    "safeguard_triggered",
    "routing_explanation_summary",
    "routing_explanation_json",
    "rationale",
    "review_status",
    "reviewed_by",
    "review_notes",
    "reviewed_at",
    "dispatch_status",
    "dispatched_at",
    "idempotency_key",
    "created_at",
)


def export_accounts_csv(
    db: Session,
    *,
    search: str | None = None,
    industry: str | None = None,
    country: str | None = None,
    account_status: str | None = None,
    min_employees: int | None = None,
    max_employees: int | None = None,
) -> bytes:
    """Export all matching accounts (without pagination caps) as UTF-8 CSV."""
    conditions = []
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                Account.company_name.ilike(pattern),
                Account.normalized_domain.ilike(pattern),
                Account.industry.ilike(pattern),
            )
        )
    if industry and industry.strip():
        conditions.append(Account.industry.ilike(industry.strip()))
    if country and country.strip():
        conditions.append(Account.country.ilike(country.strip()))
    if account_status and account_status.strip():
        conditions.append(Account.account_status == account_status.strip())
    if min_employees is not None:
        conditions.append(Account.employee_count >= min_employees)
    if max_employees is not None:
        conditions.append(Account.employee_count <= max_employees)

    signal_counts_sub = (
        select(Signal.account_id, func.count(Signal.id).label("signal_count"))
        .group_by(Signal.account_id)
        .subquery()
    )
    contact_counts_sub = (
        select(Contact.account_id, func.count(Contact.id).label("contact_count"))
        .group_by(Contact.account_id)
        .subquery()
    )

    stmt = (
        select(
            Account,
            AccountScore.total_score,
            AccountScore.priority_tier,
            func.coalesce(signal_counts_sub.c.signal_count, 0).label("signal_count"),
            func.coalesce(contact_counts_sub.c.contact_count, 0).label("contact_count"),
        )
        .outerjoin(
            AccountScore,
            and_(
                AccountScore.account_id == Account.id,
                AccountScore.is_current.is_(True),
            ),
        )
        .outerjoin(signal_counts_sub, Account.id == signal_counts_sub.c.account_id)
        .outerjoin(contact_counts_sub, Account.id == contact_counts_sub.c.account_id)
        .where(*conditions)
        .order_by(desc(Account.created_at), desc(Account.id))
    )

    rows = [
        (
            account.id,
            account.company_name,
            account.raw_domain,
            account.normalized_domain,
            account.industry,
            account.employee_count,
            account.country,
            account.website_url,
            account.account_status,
            total_score,
            priority_tier,
            int(signal_count or 0),
            int(contact_count or 0),
            account.created_at,
            account.updated_at,
        )
        for account, total_score, priority_tier, signal_count, contact_count in db.execute(
            stmt
        ).all()
    ]
    return render_csv_document(ACCOUNT_EXPORT_HEADERS, rows)


def export_signals_csv(
    db: Session,
    *,
    search: str | None = None,
    account_id: uuid.UUID | None = None,
    signal_type: str | None = None,
    min_confidence: float | None = None,
    observed_from: datetime | None = None,
    observed_to: datetime | None = None,
    ingestion_source: str | None = None,
) -> bytes:
    """Export all matching signals with account identifiers as UTF-8 CSV."""
    conditions = []
    if account_id is not None:
        conditions.append(Signal.account_id == account_id)
    if signal_type and signal_type.strip():
        conditions.append(Signal.signal_type == signal_type.strip().lower())
    if min_confidence is not None:
        conditions.append(Signal.confidence >= min_confidence)
    if observed_from is not None:
        conditions.append(Signal.observed_at >= observed_from)
    if observed_to is not None:
        conditions.append(Signal.observed_at <= observed_to)
    if ingestion_source and ingestion_source.strip():
        conditions.append(Signal.ingestion_source == ingestion_source.strip())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                Signal.evidence_excerpt.ilike(pattern),
                Signal.source_url.ilike(pattern),
                Account.company_name.ilike(pattern),
                Account.normalized_domain.ilike(pattern),
            )
        )

    stmt = (
        select(Signal, Account.company_name, Account.normalized_domain)
        .join(Account, Signal.account_id == Account.id)
        .where(*conditions)
        .order_by(desc(Signal.observed_at), desc(Signal.created_at), desc(Signal.id))
    )

    rows = [
        (
            signal.id,
            signal.account_id,
            company_name,
            normalized_domain,
            signal.signal_type,
            signal.observed_at,
            signal.source_url,
            signal.evidence_excerpt,
            signal.confidence,
            signal.ingestion_source,
            signal.dedupe_hash,
            signal.created_at,
        )
        for signal, company_name, normalized_domain in db.execute(stmt).all()
    ]
    return render_csv_document(SIGNAL_EXPORT_HEADERS, rows)


def export_research_reports_csv(
    db: Session,
    *,
    account_id: uuid.UUID | None = None,
    status: Literal["completed", "failed"] | None = None,
    insufficient_evidence: bool | None = None,
    provider_name: str | None = None,
    search: str | None = None,
) -> bytes:
    """Export all matching research reports with grounded structured fields as UTF-8 CSV."""
    conditions = []
    if account_id is not None:
        conditions.append(ResearchReport.account_id == account_id)
    if status is not None:
        conditions.append(ResearchReport.status == status)
    if insufficient_evidence is not None:
        conditions.append(ResearchReport.insufficient_evidence.is_(insufficient_evidence))
    if provider_name and provider_name.strip():
        conditions.append(ResearchReport.provider_name == provider_name.strip().lower())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                ResearchReport.summary.ilike(pattern),
                ResearchReport.icp_relevance.ilike(pattern),
                Account.company_name.ilike(pattern),
                Account.normalized_domain.ilike(pattern),
            )
        )

    stmt = (
        select(ResearchReport, Account.company_name, Account.normalized_domain)
        .join(Account, ResearchReport.account_id == Account.id)
        .where(*conditions)
        .order_by(desc(ResearchReport.created_at), desc(ResearchReport.id))
    )

    rows = []
    for report, company_name, normalized_domain in db.execute(stmt).all():
        structured = report.structured_output or {}
        evidence_gaps = structured.get("evidence_gaps", [])
        suggested_actions = structured.get("suggested_next_actions", [])
        rows.append(
            (
                report.id,
                report.account_id,
                company_name,
                normalized_domain,
                report.provider_name,
                report.model_name,
                report.status,
                report.insufficient_evidence,
                report.summary,
                report.icp_relevance,
                report.cited_signal_ids,
                evidence_gaps,
                suggested_actions,
                report.error_message,
                report.created_at,
            )
        )
    return render_csv_document(RESEARCH_REPORT_EXPORT_HEADERS, rows)


def export_routing_actions_csv(
    db: Session,
    *,
    review_status: ReviewStatus | None = None,
    priority: ActionPriority | None = None,
    account_id: uuid.UUID | None = None,
    recommended_action: str | None = None,
    recommended_owner: str | None = None,
    routing_queue: str | None = None,
    search: str | None = None,
) -> bytes:
    """Export all matching routing actions with review and routing metadata as UTF-8 CSV."""
    conditions = []
    if review_status is not None:
        conditions.append(RoutingAction.review_status == review_status)
    if priority is not None:
        conditions.append(RoutingAction.priority == priority)
    if account_id is not None:
        conditions.append(RoutingAction.account_id == account_id)
    if recommended_action and recommended_action.strip():
        conditions.append(RoutingAction.recommended_action == recommended_action.strip())
    if recommended_owner and recommended_owner.strip():
        conditions.append(RoutingAction.recommended_owner == recommended_owner.strip())
    if routing_queue and routing_queue.strip():
        conditions.append(RoutingAction.routing_queue == routing_queue.strip())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                RoutingAction.recommended_action.ilike(pattern),
                RoutingAction.recommended_owner.ilike(pattern),
                RoutingAction.rationale.ilike(pattern),
                Account.company_name.ilike(pattern),
                Account.normalized_domain.ilike(pattern),
            )
        )

    stmt = (
        select(RoutingAction, Account.company_name, Account.normalized_domain)
        .join(Account, RoutingAction.account_id == Account.id)
        .where(*conditions)
        .order_by(desc(RoutingAction.created_at), desc(RoutingAction.id))
    )

    rows = []
    for action, company_name, normalized_domain in db.execute(stmt).all():
        exp = action.routing_explanation or {}
        safeguard = exp.get("safeguard")
        safeguard_triggered = (
            safeguard.get("triggered") if isinstance(safeguard, dict) else None
        )
        rows.append(
            (
                action.id,
                action.account_id,
                company_name,
                normalized_domain,
                action.research_report_id,
                action.recommended_action,
                action.priority,
                action.recommended_owner,
                action.routing_queue,
                exp.get("matched_rule"),
                exp.get("rule_version"),
                safeguard_triggered,
                exp.get("explanation"),
                exp,
                action.rationale,
                action.review_status,
                action.reviewed_by,
                action.review_notes,
                action.reviewed_at,
                action.dispatch_status,
                action.dispatched_at,
                action.idempotency_key,
                action.created_at,
            )
        )
    return render_csv_document(ROUTING_ACTION_EXPORT_HEADERS, rows)
