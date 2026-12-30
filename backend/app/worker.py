"""PostgreSQL-backed background worker foundation with lease-token fencing."""

from __future__ import annotations

import os
import signal
import socket
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.logging import configure_logging, get_logger
from app.models.operations import WorkflowRun

logger = get_logger(__name__)


def build_worker_id() -> str:
    """Return a unique worker process identifier."""
    return f"{socket.gethostname()}:{os.getpid()}"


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
            )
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


def update_fenced_heartbeat(
    db: Session,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    processed_items: int | None = None,
    failed_items: int | None = None,
    now: datetime | None = None,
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
    )
    db.commit()
    return result.rowcount == 1


def complete_fenced_workflow_run(
    db: Session,
    job_id: uuid.UUID,
    lease_token: uuid.UUID,
    status: str = "completed",
    summary_json: dict[str, object] | None = None,
    error_message: str | None = None,
    now: datetime | None = None,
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
        values["error_message"] = error_message

    result = db.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.id == job_id,
            WorkflowRun.lease_token == lease_token,
            WorkflowRun.status == "running",
        )
        .values(**values)
    )
    db.commit()
    return result.rowcount == 1


def run_worker_loop() -> None:
    """Run the polling worker loop until terminated."""
    settings = get_settings()
    configure_logging(settings.log_level)
    worker_id = build_worker_id()
    stopping = False

    def _handle_signal(signum: int, _frame: object) -> None:
        nonlocal stopping
        logger.info("worker_shutdown_signal", worker_id=worker_id, signal=signum)
        stopping = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info(
        "worker_started",
        worker_id=worker_id,
        poll_interval_seconds=settings.worker_poll_interval_seconds,
        stale_lease_seconds=settings.worker_stale_lease_seconds,
    )

    while not stopping:
        try:
            with SessionLocal() as db:
                job = claim_next_workflow_run(
                    db=db,
                    worker_id=worker_id,
                    stale_lease_seconds=settings.worker_stale_lease_seconds,
                )
                if job is not None:
                    logger.info(
                        "workflow_job_claimed",
                        job_id=str(job.id),
                        workflow_type=job.workflow_type,
                        lease_token=str(job.lease_token),
                        attempt_count=job.attempt_count,
                    )
                    # Milestone 3 attaches concrete workflow handlers here.
                    complete_fenced_workflow_run(
                        db=db,
                        job_id=job.id,
                        lease_token=job.lease_token,
                        status="failed",
                        error_message=f"Unsupported workflow_type in M1 foundation: {job.workflow_type}",
                    )
                    continue
        except Exception as exc:  # noqa: BLE001 - worker loop must survive transient errors
            logger.error("worker_loop_error", worker_id=worker_id, error=str(exc))

        time.sleep(settings.worker_poll_interval_seconds)

    logger.info("worker_stopped", worker_id=worker_id)


if __name__ == "__main__":
    run_worker_loop()
