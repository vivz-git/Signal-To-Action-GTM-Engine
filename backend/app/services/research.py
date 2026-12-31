"""Evidence-grounded AI research service and ResearchReport persistence."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.models.accounts import Account
from app.models.intelligence import AccountScore, ResearchReport, Signal
from app.schemas.common import PaginatedResponse
from app.schemas.research import (
    GroundedEvidenceItem,
    ProviderResearchOutput,
    ResearchReportOut,
    ResearchStructuredOutput,
    SuggestedNextAction,
)
from app.schemas.scoring import AccountScoreOut
from app.services.accounts import AccountNotFoundError
from app.services.ai.base import (
    AIProvider,
    AIProviderConfigurationError,
    AIProviderError,
    AIProviderOutputError,
    EligibleSignalInput,
    ResearchContext,
)
from app.services.ai.factory import get_ai_provider
from app.services.audit import record_audit_log
from app.services.settings import get_icp_profile, get_scoring_config

_MAX_SIGNALS_FOR_CONTEXT = 20
_MIN_CONFIDENCE_THRESHOLD = 0.45


class CitationGroundingError(AIProviderOutputError):
    """Raised when AI output cites an unknown, fabricated, or cross-account signal ID."""


class ResearchGenerationError(RuntimeError):
    """Raised when AI research generation fails safely after provider/grounding checks."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        is_transient: bool = False,
        provider_status_code: int | None = None,
        failed_report_id: uuid.UUID | None = None,
        provider_name: str | None = None,
        model_name: str | None = None,
        precheck_gaps: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.is_transient = is_transient
        self.provider_status_code = provider_status_code
        self.failed_report_id = failed_report_id
        self.provider_name = provider_name
        self.model_name = model_name
        self.precheck_gaps = list(precheck_gaps or [])


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _evaluate_evidence_sufficiency(
    *,
    account: Account,
    eligible_signals: list[EligibleSignalInput],
    current_score: AccountScoreOut | None,
    stale_after_days: int,
) -> tuple[bool, list[str]]:
    """Determine pre-check insufficient_evidence flag and explicit gaps."""
    gaps: list[str] = []
    insufficient = False

    if not eligible_signals:
        insufficient = True
        gaps.append("No valid observed buying signals exist for this account.")
    else:
        qualifying_signals = [
            s
            for s in eligible_signals
            if s.age_days <= stale_after_days and s.confidence >= _MIN_CONFIDENCE_THRESHOLD
        ]
        if not qualifying_signals:
            insufficient = True
            gaps.append(
                f"No recent, sufficiently confident signal exists: at least one signal must "
                f"have age <= {stale_after_days} days and confidence >= {_MIN_CONFIDENCE_THRESHOLD:.2f}."
            )

    if not account.industry:
        gaps.append("Account industry is missing.")
    if account.employee_count is None:
        gaps.append("Account employee count is missing.")
    if not account.country:
        gaps.append("Account country is missing.")
    if current_score is None:
        gaps.append("No deterministic AccountScore snapshot has been recorded yet.")

    return insufficient, gaps


def _ground_provider_output(
    output: ProviderResearchOutput,
    *,
    eligible_by_id: dict[uuid.UUID, EligibleSignalInput],
    context: ResearchContext,
) -> ResearchStructuredOutput:
    """Verify all cited signal IDs belong to this account and populate authoritative excerpts."""
    seen_ids: list[str] = []
    seen_set: set[uuid.UUID] = set()

    for sid in output.cited_signal_ids:
        if sid not in eligible_by_id:
            raise CitationGroundingError(
                f"AI output cited unauthorized or unknown signal ID: {sid}"
            )
        if sid not in seen_set:
            seen_set.add(sid)
            seen_ids.append(str(sid))

    grounded_evidence: list[GroundedEvidenceItem] = []
    for item in output.key_evidence:
        if item.signal_id not in eligible_by_id:
            raise CitationGroundingError(
                f"AI output key_evidence referenced unauthorized or unknown signal ID: {item.signal_id}"
            )
        sig = eligible_by_id[item.signal_id]
        if item.signal_id not in seen_set:
            seen_set.add(item.signal_id)
            seen_ids.append(str(item.signal_id))

        # Populate excerpt, URL, timestamp, and confidence strictly from stored Signal record.
        grounded_evidence.append(
            GroundedEvidenceItem(
                signal_id=sig.signal_id,
                signal_type=sig.signal_type,
                observed_at=sig.observed_at,
                source_url=sig.source_url,
                confidence=sig.confidence,
                evidence_excerpt=sig.evidence_excerpt,
                relevance_note=item.relevance_note,
            )
        )

    insufficient = bool(output.insufficient_evidence or context.precheck_insufficient_evidence)
    if not context.eligible_signals:
        insufficient = True

    if context.eligible_signals and not insufficient and not seen_ids:
        raise CitationGroundingError(
            "AI output cited zero eligible signals despite sufficient evidence being available"
        )

    merged_gaps: list[str] = []
    seen_gaps: set[str] = set()
    for gap in [*context.precheck_gaps, *output.evidence_gaps]:
        cleaned = " ".join(gap.split())
        if cleaned and cleaned not in seen_gaps:
            seen_gaps.add(cleaned)
            merged_gaps.append(cleaned)

    if insufficient:
        suggested_actions = [
            SuggestedNextAction(
                action_type="human_evidence_review",
                rationale=(
                    "Insufficient evidence: route for human review before pursuing active sales outreach."
                ),
                priority="medium",
            )
        ]
    else:
        suggested_actions = list(output.suggested_next_actions)

    return ResearchStructuredOutput(
        summary=output.summary,
        icp_relevance=output.icp_relevance,
        cited_signal_ids=seen_ids,
        key_evidence=grounded_evidence,
        suggested_next_actions=suggested_actions,
        insufficient_evidence=insufficient,
        evidence_gaps=merged_gaps,
    )


def persist_failed_research_report(
    db: Session,
    *,
    account_id: uuid.UUID,
    provider_name: str,
    model_name: str,
    error_message: str,
    precheck_gaps: list[str] | None = None,
    actor: str = "operator",
    workflow_run_id: uuid.UUID | None = None,
    error_type: str = "ResearchGenerationError",
    commit: bool = True,
) -> uuid.UUID:
    """Persist a failed ResearchReport and audit entry (optionally without committing)."""
    failed_payload = ResearchStructuredOutput(
        summary="Research generation failed before producing a grounded report.",
        icp_relevance="Unavailable due to AI provider or citation-validation failure.",
        cited_signal_ids=[],
        key_evidence=[],
        suggested_next_actions=[],
        insufficient_evidence=True,
        evidence_gaps=[error_message, *(precheck_gaps or [])],
    )
    failed_report = ResearchReport(
        account_id=account_id,
        provider_name=provider_name,
        model_name=model_name,
        summary=failed_payload.summary,
        icp_relevance=failed_payload.icp_relevance,
        structured_output=failed_payload.model_dump(mode="json"),
        cited_signal_ids=[],
        insufficient_evidence=True,
        status="failed",
        error_message=error_message,
    )
    db.add(failed_report)
    db.flush()
    record_audit_log(
        db,
        actor=actor,
        event_type="research_report_failed",
        entity_type="research_report",
        entity_id=str(failed_report.id),
        account_id=account_id,
        workflow_run_id=workflow_run_id,
        details={
            "provider_name": provider_name,
            "model_name": model_name,
            "error_type": error_type,
            "error": error_message,
        },
    )
    if commit:
        db.commit()
    return failed_report.id


def generate_and_persist_research(
    db: Session,
    account_id: uuid.UUID,
    *,
    provider: AIProvider | None = None,
    evaluated_at: datetime | None = None,
    actor: str = "operator",
    workflow_run_id: uuid.UUID | None = None,
    commit: bool = True,
    persist_failed_report: bool = True,
) -> ResearchReportOut:
    """Load stored account/score/ICP/signals, run AI provider, ground citations, and persist."""
    account = db.get(Account, account_id)
    if account is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    icp_profile = get_icp_profile(db).config
    scoring_config = get_scoring_config(db).config
    now_utc = _ensure_utc(evaluated_at or datetime.now(UTC))

    current_score_row = db.scalar(
        select(AccountScore).where(
            AccountScore.account_id == account_id,
            AccountScore.is_current.is_(True),
        )
    )
    current_score = (
        AccountScoreOut.model_validate(current_score_row)
        if current_score_row is not None
        else None
    )

    stored_signals = db.scalars(
        select(Signal)
        .where(Signal.account_id == account_id, Signal.observed_at <= now_utc)
        .order_by(desc(Signal.observed_at), desc(Signal.created_at), Signal.id)
        .limit(_MAX_SIGNALS_FOR_CONTEXT)
    ).all()

    eligible_signals: list[EligibleSignalInput] = []
    for sig in stored_signals:
        obs_utc = _ensure_utc(sig.observed_at)
        age_days = max(0.0, (now_utc - obs_utc).total_seconds() / 86400.0)
        eligible_signals.append(
            EligibleSignalInput(
                signal_id=sig.id,
                signal_type=sig.signal_type,
                observed_at=obs_utc,
                source_url=sig.source_url,
                evidence_excerpt=sig.evidence_excerpt,
                confidence=sig.confidence,
                age_days=age_days,
            )
        )

    precheck_insufficient, precheck_gaps = _evaluate_evidence_sufficiency(
        account=account,
        eligible_signals=eligible_signals,
        current_score=current_score,
        stale_after_days=scoring_config.stale_after_days,
    )

    context = ResearchContext(
        account_id=account.id,
        company_name=account.company_name,
        normalized_domain=account.normalized_domain,
        industry=account.industry,
        employee_count=account.employee_count,
        country=account.country,
        icp_profile=icp_profile,
        current_score=current_score,
        eligible_signals=eligible_signals,
        precheck_insufficient_evidence=precheck_insufficient,
        precheck_gaps=precheck_gaps,
        evaluated_at=now_utc,
    )

    active_provider = provider or get_ai_provider()
    eligible_by_id = {s.signal_id: s for s in eligible_signals}

    try:
        raw_output = active_provider.generate_research(context)
        grounded = _ground_provider_output(
            raw_output,
            eligible_by_id=eligible_by_id,
            context=context,
        )
    except AIProviderConfigurationError:
        raise
    except AIProviderError as exc:
        safe_error = str(exc)
        failed_report_id: uuid.UUID | None = None
        if persist_failed_report:
            failed_report_id = persist_failed_research_report(
                db,
                account_id=account_id,
                provider_name=active_provider.provider_name,
                model_name=active_provider.model_name,
                error_message=safe_error,
                precheck_gaps=precheck_gaps,
                actor=actor,
                workflow_run_id=workflow_run_id,
                error_type=type(exc).__name__,
                commit=commit,
            )
        http_status = 429 if exc.status_code == 429 else 502
        raise ResearchGenerationError(
            safe_error,
            status_code=http_status,
            is_transient=exc.is_transient,
            provider_status_code=exc.status_code,
            failed_report_id=failed_report_id,
            provider_name=active_provider.provider_name,
            model_name=active_provider.model_name,
            precheck_gaps=precheck_gaps,
        ) from exc

    report = ResearchReport(
        account_id=account_id,
        provider_name=active_provider.provider_name,
        model_name=active_provider.model_name,
        summary=grounded.summary,
        icp_relevance=grounded.icp_relevance,
        structured_output=grounded.model_dump(mode="json"),
        cited_signal_ids=grounded.cited_signal_ids,
        insufficient_evidence=grounded.insufficient_evidence,
        status="completed",
        error_message=None,
    )
    db.add(report)
    db.flush()

    record_audit_log(
        db,
        actor=actor,
        event_type="research_report_generated",
        entity_type="research_report",
        entity_id=str(report.id),
        account_id=account_id,
        workflow_run_id=workflow_run_id,
        details={
            "provider_name": report.provider_name,
            "model_name": report.model_name,
            "cited_signal_count": len(grounded.cited_signal_ids),
            "insufficient_evidence": grounded.insufficient_evidence,
        },
    )
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(report)
    return ResearchReportOut.model_validate(report)


def list_account_reports(
    db: Session,
    account_id: uuid.UUID,
    *,
    page: int = 1,
    page_size: int = 20,
) -> PaginatedResponse[ResearchReportOut]:
    """Return saved ResearchReports for an account, ordered newest first."""
    if db.get(Account, account_id) is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    total = (
        db.scalar(
            select(func.count(ResearchReport.id)).where(ResearchReport.account_id == account_id)
        )
        or 0
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    offset = (page - 1) * page_size

    rows = db.scalars(
        select(ResearchReport)
        .where(ResearchReport.account_id == account_id)
        .order_by(desc(ResearchReport.created_at), desc(ResearchReport.id))
        .offset(offset)
        .limit(page_size)
    ).all()

    return PaginatedResponse[ResearchReportOut](
        items=[ResearchReportOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )
