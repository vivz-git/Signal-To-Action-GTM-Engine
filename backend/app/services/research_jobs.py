"""Service helpers for enqueueing and inspecting account research WorkflowRun jobs."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.accounts import Account
from app.models.operations import WorkflowRun
from app.schemas.research import ResearchJobOut, ResearchJobResultSummary
from app.services.accounts import AccountNotFoundError
from app.services.audit import record_audit_log

ACCOUNT_RESEARCH_WORKFLOW = "account_research"
_MAX_IDEMPOTENCY_KEY_LENGTH = 128


class InvalidIdempotencyKeyError(ValueError):
    """Raised when an explicit Idempotency-Key header is blank or overly long."""


class IdempotencyConflictError(RuntimeError):
    """Raised when an Idempotency-Key is reused across different accounts or workflows."""


class WorkflowJobNotFoundError(LookupError):
    """Raised when a requested job does not exist or does not belong to the target account."""


def _clean_idempotency_key(raw_key: str | None) -> str | None:
    if raw_key is None:
        return None
    cleaned = raw_key.strip()
    if not cleaned:
        raise InvalidIdempotencyKeyError("Idempotency-Key header must not be blank")
    if len(cleaned) > _MAX_IDEMPOTENCY_KEY_LENGTH:
        raise InvalidIdempotencyKeyError(
            f"Idempotency-Key header must not exceed {_MAX_IDEMPOTENCY_KEY_LENGTH} characters"
        )
    return cleaned


def _validate_existing_idempotent_job(
    existing: WorkflowRun, *, account_id: uuid.UUID
) -> ResearchJobOut:
    existing_account_id = (
        str(existing.payload_json.get("account_id"))
        if isinstance(existing.payload_json, dict) and "account_id" in existing.payload_json
        else None
    )
    if (
        existing.workflow_type != ACCOUNT_RESEARCH_WORKFLOW
        or existing_account_id != str(account_id)
    ):
        raise IdempotencyConflictError(
            "Idempotency-Key is already associated with a different account or workflow"
        )
    return to_research_job_out(existing, account_id=account_id)


def to_research_job_out(job: WorkflowRun, *, account_id: uuid.UUID) -> ResearchJobOut:
    """Serialize WorkflowRun into an account-scoped ResearchJobOut without internal payloads."""
    raw_summary = job.summary_json if isinstance(job.summary_json, dict) else {}
    result_summary: ResearchJobResultSummary | None = None
    if raw_summary:
        result_summary = ResearchJobResultSummary.model_validate(raw_summary)

    return ResearchJobOut(
        job_id=job.id,
        account_id=account_id,
        workflow_type=job.workflow_type,
        status=job.status,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        total_items=job.total_items,
        processed_items=job.processed_items,
        failed_items=job.failed_items,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        error_message=job.error_message,
        result_summary=result_summary,
    )


def enqueue_account_research_job(
    db: Session,
    account_id: uuid.UUID,
    *,
    idempotency_key: str | None = None,
    actor: str = "operator",
) -> ResearchJobOut:
    """Create a pending WorkflowRun for asynchronous account research (or replay idempotently)."""
    cleaned_key = _clean_idempotency_key(idempotency_key)

    account = db.get(Account, account_id)
    if account is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    if cleaned_key is not None:
        existing = db.scalar(
            select(WorkflowRun).where(WorkflowRun.idempotency_key == cleaned_key)
        )
        if existing is not None:
            return _validate_existing_idempotent_job(existing, account_id=account_id)

    job = WorkflowRun(
        workflow_type=ACCOUNT_RESEARCH_WORKFLOW,
        status="pending",
        idempotency_key=cleaned_key,
        payload_json={"account_id": str(account_id), "requested_by": actor},
        total_items=1,
        processed_items=0,
        failed_items=0,
        max_attempts=3,
    )

    try:
        with db.begin_nested():
            db.add(job)
            db.flush()
    except IntegrityError:
        if cleaned_key is not None:
            existing = db.scalar(
                select(WorkflowRun).where(WorkflowRun.idempotency_key == cleaned_key)
            )
            if existing is not None:
                return _validate_existing_idempotent_job(existing, account_id=account_id)
        raise

    record_audit_log(
        db,
        actor=actor,
        event_type="research_job_enqueued",
        entity_type="workflow_run",
        entity_id=str(job.id),
        account_id=account_id,
        workflow_run_id=job.id,
        details={
            "workflow_type": ACCOUNT_RESEARCH_WORKFLOW,
            "total_items": 1,
            "has_idempotency_key": cleaned_key is not None,
        },
    )
    db.commit()
    db.refresh(job)
    return to_research_job_out(job, account_id=account_id)


def get_account_research_job(
    db: Session,
    account_id: uuid.UUID,
    job_id: uuid.UUID,
) -> ResearchJobOut:
    """Return status for an account_research WorkflowRun belonging to account_id."""
    if db.get(Account, account_id) is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    job = db.get(WorkflowRun, job_id)
    if job is None or job.workflow_type != ACCOUNT_RESEARCH_WORKFLOW:
        raise WorkflowJobNotFoundError(f"Research job {job_id} not found for account {account_id}")

    payload_account_id = (
        str(job.payload_json.get("account_id"))
        if isinstance(job.payload_json, dict) and "account_id" in job.payload_json
        else None
    )
    if payload_account_id != str(account_id):
        raise WorkflowJobNotFoundError(f"Research job {job_id} not found for account {account_id}")

    return to_research_job_out(job, account_id=account_id)
