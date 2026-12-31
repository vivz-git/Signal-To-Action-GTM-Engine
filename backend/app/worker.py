"""PostgreSQL-backed background worker with atomic persistence and lease-token fencing."""

from __future__ import annotations

import os
import signal
import socket
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Self

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import SessionLocal
from app.core.logging import configure_logging, get_logger
from app.core.retry import compute_backoff_delay
from app.models.accounts import Account
from app.models.operations import WorkflowRun
from app.services.accounts import AccountNotFoundError
from app.services.ai.base import AIProvider, AIProviderConfigurationError
from app.services.ai.factory import get_ai_provider
from app.services.audit import record_audit_log
from app.services.research import (
    ResearchGenerationError,
    generate_and_persist_research,
    persist_failed_research_report,
)
from app.services.research_jobs import ACCOUNT_RESEARCH_WORKFLOW

logger = get_logger(__name__)

_DEFAULT_WORKER_RETRY_BASE_SECONDS = 5.0
_DEFAULT_WORKER_RETRY_MAX_SECONDS = 60.0
_MAX_SAFE_ERROR_LENGTH = 500


def build_worker_id() -> str:
    """Return a unique worker process identifier."""
    return f"{socket.gethostname()}:{os.getpid()}"


def _sanitize_error_text(message: str) -> str:
    cleaned = " ".join(message.split())
    if len(cleaned) <= _MAX_SAFE_ERROR_LENGTH:
        return cleaned
    return cleaned[: _MAX_SAFE_ERROR_LENGTH - 3] + "..."


def _extract_account_id_from_payload(payload_json: object) -> uuid.UUID | None:
    if not isinstance(payload_json, dict):
        return None
    raw = payload_json.get("account_id")
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return uuid.UUID(raw.strip())
    except ValueError:
        return None


def _extract_payload_account_id(job: WorkflowRun) -> uuid.UUID | None:
    return _extract_account_id_from_payload(job.payload_json)


def _resolve_existing_account_ids(
    db: Session, candidates: set[uuid.UUID]
) -> set[uuid.UUID]:
    """Return the subset of candidate UUIDs currently present in accounts."""
    if not candidates:
        return set()
    return set(db.scalars(select(Account.id).where(Account.id.in_(candidates))).all())


def _resolve_existing_account_id(
    db: Session, candidate_account_id: uuid.UUID | None
) -> uuid.UUID | None:
    """Return candidate_account_id only when the account exists in PostgreSQL."""
    if candidate_account_id is None:
        return None
    if candidate_account_id in _resolve_existing_account_ids(db, {candidate_account_id}):
        return candidate_account_id
    return None


def claim_next_workflow_run(
    db: Session,
    worker_id: str,
    stale_lease_seconds: int = 120,
    now: datetime | None = None,
) -> WorkflowRun | None:
    """Safely claim a pending or stale-running WorkflowRun with a fresh lease_token."""
    current_time = now or datetime.now(UTC)
    stale_cutoff = current_time - timedelta(seconds=stale_lease_seconds)

    stmt = (
        select(WorkflowRun)
        .where(
            WorkflowRun.attempt_count < WorkflowRun.max_attempts,
            or_(
                and_(
                    WorkflowRun.status == "pending",
                    or_(
                        WorkflowRun.next_run_at.is_(None),
                        WorkflowRun.next_run_at <= current_time,
                    ),
                ),
                and_(
                    WorkflowRun.status == "running",
                    WorkflowRun.heartbeat_at.is_not(None),
                    WorkflowRun.heartbeat_at < stale_cutoff,
                ),
            ),
        )
        .order_by(WorkflowRun.created_at.asc())
        .with_for_update(skip_locked=True)
        .limit(1)
    )

    job = db.execute(stmt).scalar_one_or_none()
    if job is None:
        return None

    new_lease = uuid.uuid4()
    job.status = "running"
    job.lease_token = new_lease
    job.locked_by = worker_id
    job.locked_at = current_time
    job.heartbeat_at = current_time
    if job.started_at is None:
        job.started_at = current_time
    job.attempt_count += 1
    db.commit()
    db.refresh(job)
    return job


_EXHAUSTED_LEASE_MESSAGE = "Worker lease expired after attempts were exhausted."


def fail_exhausted_stale_workflow_runs(
    db: Session,
    stale_lease_seconds: int = 120,
    now: datetime | None = None,
) -> int:
    """Finalize stale running jobs past max_attempts and emit AuditLogs in one transaction."""
    current_time = now or datetime.now(UTC)
    stale_cutoff = current_time - timedelta(seconds=stale_lease_seconds)

    stmt = (
        update(WorkflowRun)
        .where(
            WorkflowRun.status == "running",
            WorkflowRun.heartbeat_at.is_not(None),
            WorkflowRun.heartbeat_at < stale_cutoff,
            WorkflowRun.attempt_count >= WorkflowRun.max_attempts,
        )
        .values(
            status="failed",
            failed_items=WorkflowRun.total_items,
            completed_at=current_time,
            heartbeat_at=current_time,
            locked_by=None,
            lease_token=None,
            error_message=_EXHAUSTED_LEASE_MESSAGE,
        )
        .returning(
            WorkflowRun.id,
            WorkflowRun.workflow_type,
            WorkflowRun.attempt_count,
            WorkflowRun.max_attempts,
            WorkflowRun.payload_json,
        )
        .execution_options(synchronize_session=False)
    )
    updated_rows = db.execute(stmt).all()
    if updated_rows:
        candidate_ids = {
            cid
            for _, _, _, _, payload_json in updated_rows
            if (cid := _extract_account_id_from_payload(payload_json)) is not None
        }
        existing_account_ids = _resolve_existing_account_ids(db, candidate_ids)
        for job_id, workflow_type, attempt_count, max_attempts, payload_json in updated_rows:
            candidate_id = _extract_account_id_from_payload(payload_json)
            account_id = candidate_id if candidate_id in existing_account_ids else None
            record_audit_log(
                db,
                actor="worker",
                event_type="research_job_failed",
                entity_type="workflow_run",
                entity_id=str(job_id),
                account_id=account_id,
                workflow_run_id=job_id,
                details={
                    "workflow_type": workflow_type,
                    "attempt_count": attempt_count,
                    "max_attempts": max_attempts,
                    "error": _EXHAUSTED_LEASE_MESSAGE,
                },
            )
    db.commit()
    return len(updated_rows)


def update_fenced_heartbeat(
    db: Session,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    processed_items: int | None = None,
    failed_items: int | None = None,
    now: datetime | None = None,
    *,
    commit: bool = True,
) -> bool:
    """Update heartbeat/progress only if the caller still holds the current lease_token."""
    current_time = now or datetime.now(UTC)
    values: dict[str, object] = {"heartbeat_at": current_time}
    if processed_items is not None:
        values["processed_items"] = processed_items
    if failed_items is not None:
        values["failed_items"] = failed_items

    result = db.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == job_id,
            WorkflowRun.lease_token == lease_token,
            WorkflowRun.status == "running",
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if commit:
        db.commit()
    return result.rowcount == 1


def requeue_fenced_workflow_run(
    db: Session,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    *,
    next_run_at: datetime,
    error_message: str,
    now: datetime | None = None,
    commit: bool = True,
) -> bool:
    """Return a claimed WorkflowRun back to pending for retry if lease_token matches."""
    current_time = now or datetime.now(UTC)
    result = db.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == job_id,
            WorkflowRun.lease_token == lease_token,
            WorkflowRun.status == "running",
        )
        .values(
            status="pending",
            next_run_at=next_run_at,
            error_message=_sanitize_error_text(error_message),
            heartbeat_at=current_time,
            locked_by=None,
            lease_token=None,
        )
        .execution_options(synchronize_session=False)
    )
    if commit:
        db.commit()
    return result.rowcount == 1


def complete_fenced_workflow_run(
    db: Session,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    status: str = "completed",
    summary_json: dict[str, object] | None = None,
    error_message: str | None = None,
    processed_items: int | None = None,
    failed_items: int | None = None,
    now: datetime | None = None,
    *,
    commit: bool = True,
) -> bool:
    """Finalize a WorkflowRun only if lease_token matches the active claim."""
    current_time = now or datetime.now(UTC)
    values: dict[str, object] = {
        "status": status,
        "completed_at": current_time,
        "heartbeat_at": current_time,
        "locked_by": None,
        "lease_token": None,
    }
    if summary_json is not None:
        values["summary_json"] = summary_json
    if error_message is not None:
        values["error_message"] = _sanitize_error_text(error_message)
    if processed_items is not None:
        values["processed_items"] = processed_items
    if failed_items is not None:
        values["failed_items"] = failed_items

    result = db.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == job_id,
            WorkflowRun.lease_token == lease_token,
            WorkflowRun.status == "running",
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if commit:
        db.commit()
    return result.rowcount == 1


class _HeartbeatMonitor:
    """Background heartbeat updater using an isolated DB session per tick."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        job_id: uuid.UUID,
        lease_token: uuid.UUID,
        interval_seconds: float,
    ) -> None:
        self._session_factory = session_factory
        self._job_id = job_id
        self._lease_token = lease_token
        self._interval_seconds = max(0.02, interval_seconds)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.ticks = 0
        self.lease_lost = False

    def __enter__(self) -> Self:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _run(self) -> None:
        while not self._stop_event.wait(self._interval_seconds):
            try:
                with self._session_factory() as hb_db:
                    updated = update_fenced_heartbeat(
                        db=hb_db,
                        job_id=self._job_id,
                        lease_token=self._lease_token,
                    )
                    if not updated:
                        self.lease_lost = True
                        logger.warning(
                            "workflow_heartbeat_lease_lost",
                            job_id=str(self._job_id),
                        )
                        return
                    self.ticks += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "workflow_heartbeat_error",
                    job_id=str(self._job_id),
                    error_type=type(exc).__name__,
                )

    def __exit__(self, *_exc: object) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)


def _abort_on_lost_lease(db: Session, job: WorkflowRun, *, stage: str) -> bool:
    """Roll back any uncommitted research/audit writes and log lease loss."""
    db.rollback()
    logger.warning(
        "workflow_job_lease_lost",
        job_id=str(job.id),
        workflow_type=job.workflow_type,
        stage=stage,
    )
    return False


def _finalize_failed_job(
    db: Session,
    *,
    job: WorkflowRun,
    lease_token: uuid.UUID,
    account_id: uuid.UUID | None,
    error_message: str,
    summary_json: dict[str, object] | None = None,
    now: datetime | None = None,
) -> bool:
    updated = complete_fenced_workflow_run(
        db=db,
        job_id=job.id,
        lease_token=lease_token,
        status="failed",
        summary_json=summary_json,
        error_message=error_message,
        processed_items=0,
        failed_items=max(1, job.total_items),
        now=now,
        commit=False,
    )
    if not updated:
        return _abort_on_lost_lease(db, job, stage="finalize_failed")

    audit_account_id = _resolve_existing_account_id(db, account_id)
    record_audit_log(
        db,
        actor="worker",
        event_type="research_job_failed",
        entity_type="workflow_run",
        entity_id=str(job.id),
        account_id=audit_account_id,
        workflow_run_id=job.id,
        details={
            "workflow_type": job.workflow_type,
            "attempt_count": job.attempt_count,
            "error": _sanitize_error_text(error_message),
        },
    )
    db.commit()
    return True


def _resolve_worker_provider(
    settings: Settings,
    provider_override: AIProvider | None,
) -> AIProvider:
    if provider_override is not None:
        return provider_override
    # Worker manages WorkflowRun retries at the job layer; disable extra HTTP retry loops here
    # so retries remain bounded cleanly by WorkflowRun.max_attempts.
    worker_settings = settings.model_copy(update={"ai_max_retries": 0})
    return get_ai_provider(worker_settings)


def _handle_account_research_job(
    db: Session,
    job: WorkflowRun,
    lease_token: uuid.UUID,
    *,
    settings: Settings,
    provider: AIProvider | None = None,
    session_factory: sessionmaker[Session] | None = None,
    heartbeat_interval_seconds: float | None = None,
    now: datetime | None = None,
) -> bool:
    """Execute account research, keep DB writes atomic with lease fencing, and handle retries."""
    current_time = now or datetime.now(UTC)
    account_id = _extract_payload_account_id(job)
    if account_id is None:
        return _finalize_failed_job(
            db,
            job=job,
            lease_token=lease_token,
            account_id=None,
            error_message="Invalid account_research payload: missing or invalid account_id",
            now=current_time,
        )

    hb_factory = session_factory or sessionmaker(
        bind=db.get_bind(),
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )
    hb_interval = (
        heartbeat_interval_seconds
        if heartbeat_interval_seconds is not None
        else max(1.0, min(settings.worker_stale_lease_seconds / 3.0, 15.0))
    )

    hb_monitor: _HeartbeatMonitor | None = None
    try:
        active_provider = _resolve_worker_provider(settings, provider)
        with _HeartbeatMonitor(
            session_factory=hb_factory,
            job_id=job.id,
            lease_token=lease_token,
            interval_seconds=hb_interval,
        ) as monitor:
            hb_monitor = monitor
            report = generate_and_persist_research(
                db,
                account_id,
                provider=active_provider,
                evaluated_at=current_time,
                actor="worker",
                workflow_run_id=job.id,
                commit=False,
                persist_failed_report=False,
            )
    except (AccountNotFoundError, AIProviderConfigurationError) as exc:
        if hb_monitor is not None and hb_monitor.lease_lost:
            return _abort_on_lost_lease(db, job, stage="heartbeat_lost_before_failure")
        return _finalize_failed_job(
            db,
            job=job,
            lease_token=lease_token,
            account_id=account_id,
            error_message=str(exc),
            now=current_time,
        )
    except ResearchGenerationError as exc:
        if hb_monitor is not None and hb_monitor.lease_lost:
            return _abort_on_lost_lease(db, job, stage="heartbeat_lost_during_research_error")

        # Never retry HTTP 429 quota limits, auth failures, or malformed/bad citations.
        should_requeue = (
            exc.is_transient
            and exc.provider_status_code != 429
            and job.attempt_count < job.max_attempts
        )
        if should_requeue:
            delay_seconds = compute_backoff_delay(
                max(0, job.attempt_count - 1),
                base_delay_seconds=_DEFAULT_WORKER_RETRY_BASE_SECONDS,
                max_delay_seconds=_DEFAULT_WORKER_RETRY_MAX_SECONDS,
            )
            next_run = current_time + timedelta(seconds=delay_seconds)
            requeued = requeue_fenced_workflow_run(
                db=db,
                job_id=job.id,
                lease_token=lease_token,
                next_run_at=next_run,
                error_message=str(exc),
                now=current_time,
                commit=False,
            )
            if not requeued:
                return _abort_on_lost_lease(db, job, stage="requeue_fenced")
            record_audit_log(
                db,
                actor="worker",
                event_type="research_job_retry_scheduled",
                entity_type="workflow_run",
                entity_id=str(job.id),
                account_id=account_id,
                workflow_run_id=job.id,
                details={
                    "attempt_count": job.attempt_count,
                    "max_attempts": job.max_attempts,
                    "next_run_at": next_run.isoformat(),
                    "error": _sanitize_error_text(str(exc)),
                },
            )
            db.commit()
            return True

        # Terminal research failure: flush failed report and commit atomically with fenced failure.
        failed_report_id = persist_failed_research_report(
            db,
            account_id=account_id,
            provider_name=exc.provider_name or settings.ai_provider,
            model_name=exc.model_name or "unknown",
            error_message=str(exc),
            precheck_gaps=exc.precheck_gaps,
            actor="worker",
            workflow_run_id=job.id,
            error_type="ResearchGenerationError",
            commit=False,
        )
        return _finalize_failed_job(
            db,
            job=job,
            lease_token=lease_token,
            account_id=account_id,
            error_message=str(exc),
            summary_json={"failed_report_id": str(failed_report_id)},
            now=current_time,
        )
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.error(
            "workflow_handler_unexpected_error",
            job_id=str(job.id),
            workflow_type=job.workflow_type,
            error_type=type(exc).__name__,
        )
        if hb_monitor is not None and hb_monitor.lease_lost:
            return _abort_on_lost_lease(db, job, stage="heartbeat_lost_unexpected_error")
        return _finalize_failed_job(
            db,
            job=job,
            lease_token=lease_token,
            account_id=account_id,
            error_message=f"Unexpected worker execution error ({type(exc).__name__})",
            now=current_time,
        )

    # Actionable early stop if the heartbeat monitor already observed lease loss during the AI call.
    if hb_monitor is not None and hb_monitor.lease_lost:
        return _abort_on_lost_lease(db, job, stage="heartbeat_lost_before_completion")

    # Authoritative database fencing: verify lease_token in the SAME transaction as ResearchReport.
    summary_payload: dict[str, object] = {
        "research_report_id": str(report.id),
        "provider_name": report.provider_name,
        "model_name": report.model_name,
        "insufficient_evidence": report.insufficient_evidence,
        "cited_signal_count": len(report.cited_signal_ids),
    }
    completed = complete_fenced_workflow_run(
        db=db,
        job_id=job.id,
        lease_token=lease_token,
        status="completed",
        summary_json=summary_payload,
        processed_items=1,
        failed_items=0,
        now=current_time,
        commit=False,
    )
    if not completed:
        return _abort_on_lost_lease(db, job, stage="complete_fenced")

    record_audit_log(
        db,
        actor="worker",
        event_type="research_job_completed",
        entity_type="workflow_run",
        entity_id=str(job.id),
        account_id=account_id,
        workflow_run_id=job.id,
        details=summary_payload,
    )
    db.commit()
    return True


WorkflowHandler = Callable[..., bool]
WORKFLOW_HANDLERS: dict[str, WorkflowHandler] = {
    ACCOUNT_RESEARCH_WORKFLOW: _handle_account_research_job,
}


def process_claimed_job(
    db: Session,
    job: WorkflowRun,
    *,
    settings: Settings | None = None,
    provider: AIProvider | None = None,
    session_factory: sessionmaker[Session] | None = None,
    heartbeat_interval_seconds: float | None = None,
    now: datetime | None = None,
) -> bool:
    """Dispatch a claimed WorkflowRun to a registered handler or fail safely."""
    if job.lease_token is None:
        return False

    lease_token = job.lease_token
    cfg = settings or get_settings()
    handler = WORKFLOW_HANDLERS.get(job.workflow_type)
    if handler is None:
        account_id = _extract_payload_account_id(job)
        return _finalize_failed_job(
            db,
            job=job,
            lease_token=lease_token,
            account_id=account_id,
            error_message=f"Unsupported workflow_type: {job.workflow_type}",
            now=now,
        )

    return handler(
        db,
        job,
        lease_token,
        settings=cfg,
        provider=provider,
        session_factory=session_factory,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
        now=now,
    )


def run_once(
    db: Session,
    *,
    worker_id: str,
    settings: Settings | None = None,
    provider: AIProvider | None = None,
    session_factory: sessionmaker[Session] | None = None,
    heartbeat_interval_seconds: float | None = None,
    now: datetime | None = None,
) -> bool:
    """Sweep expired exhausted leases, claim up to one job, and execute it."""
    cfg = settings or get_settings()
    fail_exhausted_stale_workflow_runs(
        db=db,
        stale_lease_seconds=cfg.worker_stale_lease_seconds,
        now=now,
    )
    job = claim_next_workflow_run(
        db=db,
        worker_id=worker_id,
        stale_lease_seconds=cfg.worker_stale_lease_seconds,
        now=now,
    )
    if job is None:
        return False

    logger.info(
        "workflow_job_claimed",
        job_id=str(job.id),
        workflow_type=job.workflow_type,
        lease_token=str(job.lease_token),
        attempt_count=job.attempt_count,
    )
    process_claimed_job(
        db,
        job,
        settings=cfg,
        provider=provider,
        session_factory=session_factory,
        heartbeat_interval_seconds=heartbeat_interval_seconds,
        now=now,
    )
    return True


def run_worker_loop() -> None:
    """Run the polling worker loop until terminated."""
    settings = get_settings()
    configure_logging(settings.log_level)
    worker_id = build_worker_id()
    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("worker_shutdown_signal", worker_id=worker_id, signal=signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info(
        "worker_started",
        worker_id=worker_id,
        poll_interval_seconds=settings.worker_poll_interval_seconds,
        stale_lease_seconds=settings.worker_stale_lease_seconds,
    )

    while not stop_event.is_set():
        processed = False
        try:
            with SessionLocal() as db:
                processed = run_once(db, worker_id=worker_id, settings=settings)
        except Exception as exc:  # noqa: BLE001 - worker loop must survive transient DB errors
            logger.error(
                "worker_loop_error",
                worker_id=worker_id,
                error_type=type(exc).__name__,
            )

        if processed:
            continue
        stop_event.wait(settings.worker_poll_interval_seconds)

    logger.info("worker_stopped", worker_id=worker_id)


if __name__ == "__main__":
    run_worker_loop()
