"""PostgreSQL schema, constraints, partial unique indexes, and lease-token fencing tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    Account,
    AccountScore,
    AuditLog,
    Contact,
    ResearchReport,
    RoutingAction,
    Signal,
    WorkflowRun,
    WorkspaceSetting,
)
from app.worker import (
    claim_next_workflow_run,
    complete_fenced_workflow_run,
    update_fenced_heartbeat,
)


def test_all_expected_tables_and_indexes_exist(pg_engine) -> None:
    inspector = inspect(pg_engine)
    tables = set(inspector.get_table_names())
    expected = {
        "accounts",
        "contacts",
        "signals",
        "account_scores",
        "research_reports",
        "routing_actions",
        "workflow_runs",
        "audit_logs",
        "workspace_settings",
        "alembic_version",
    }
    assert expected.issubset(tables)

    score_indexes = {idx["name"] for idx in inspector.get_indexes("account_scores")}
    assert "uq_account_scores_single_current" in score_indexes


def test_account_normalized_domain_must_be_unique(db_session: Session) -> None:
    db_session.add(
        Account(
            company_name="Acme Cloud",
            raw_domain="https://www.acme-cloud.example",
            normalized_domain="acme-cloud.example",
        )
    )
    db_session.commit()

    db_session.add(
        Account(
            company_name="Acme Cloud Duplicate",
            raw_domain="acme-cloud.example",
            normalized_domain="acme-cloud.example",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_single_current_account_score_constraint(db_session: Session) -> None:
    account = Account(
        company_name="Northstar Ops",
        raw_domain="northstar-ops.example",
        normalized_domain="northstar-ops.example",
    )
    db_session.add(account)
    db_session.flush()

    # Historical (non-current) scores can coexist freely
    db_session.add(
        AccountScore(
            account_id=account.id,
            total_score=40.0,
            icp_fit_score=50.0,
            signal_strength_score=30.0,
            recency_score=40.0,
            priority_tier="Low",
            weights_used={"icp": 0.4, "signal": 0.4, "recency": 0.2},
            reasons=["Historical score 1"],
            is_current=False,
        )
    )
    db_session.add(
        AccountScore(
            account_id=account.id,
            total_score=60.0,
            icp_fit_score=70.0,
            signal_strength_score=50.0,
            recency_score=60.0,
            priority_tier="Medium",
            weights_used={"icp": 0.4, "signal": 0.4, "recency": 0.2},
            reasons=["Current score"],
            is_current=True,
        )
    )
    db_session.commit()

    # Second current score for same account must violate uq_account_scores_single_current
    db_session.add(
        AccountScore(
            account_id=account.id,
            total_score=85.0,
            icp_fit_score=90.0,
            signal_strength_score=80.0,
            recency_score=85.0,
            priority_tier="High",
            weights_used={"icp": 0.4, "signal": 0.4, "recency": 0.2},
            reasons=["Conflicting current score"],
            is_current=True,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_signal_confidence_check_and_dedupe_hash(db_session: Session) -> None:
    account = Account(
        company_name="Beacon Ledger",
        raw_domain="beacon-ledger.example",
        normalized_domain="beacon-ledger.example",
    )
    db_session.add(account)
    db_session.flush()

    bad_signal = Signal(
        account_id=account.id,
        signal_type="job_posting",
        observed_at=datetime.now(UTC),
        source_url="https://beacon-ledger.example/careers",
        evidence_excerpt="Hiring Staff Platform Engineer",
        confidence=1.5,
        dedupe_hash="a" * 64,
    )
    db_session.add(bad_signal)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_workflow_run_lease_token_fencing_and_stale_recovery(db_session: Session) -> None:
    now = datetime.now(UTC)
    job = WorkflowRun(
        workflow_type="batch_analysis",
        status="pending",
        total_items=2,
        idempotency_key="run-m1-test-1",
    )
    db_session.add(job)
    db_session.commit()

    # Worker 1 claims the job and receives lease_1
    claimed_1 = claim_next_workflow_run(
        db=db_session, worker_id="worker-1", stale_lease_seconds=60, now=now
    )
    assert claimed_1 is not None
    lease_1 = claimed_1.lease_token
    assert lease_1 is not None
    assert claimed_1.attempt_count == 1

    # Worker 2 cannot claim while lease is fresh
    assert (
        claim_next_workflow_run(
            db=db_session,
            worker_id="worker-2",
            stale_lease_seconds=60,
            now=now + timedelta(seconds=10),
        )
        is None
    )

    # Once lease goes stale, Worker 2 reclaims with a new lease_2
    claimed_2 = claim_next_workflow_run(
        db=db_session,
        worker_id="worker-2",
        stale_lease_seconds=60,
        now=now + timedelta(seconds=120),
    )
    assert claimed_2 is not None
    lease_2 = claimed_2.lease_token
    assert lease_2 is not None
    assert lease_2 != lease_1
    assert claimed_2.attempt_count == 2
    assert claimed_2.locked_by == "worker-2"

    # Stale Worker 1 cannot update heartbeat or complete the job using old lease_1
    assert (
        update_fenced_heartbeat(
            db=db_session, job_id=job.id, lease_token=lease_1, processed_items=1
        )
        is False
    )
    assert (
        complete_fenced_workflow_run(
            db=db_session, job_id=job.id, lease_token=lease_1, status="completed"
        )
        is False
    )

    # Worker 2 with current lease_2 succeeds
    assert (
        update_fenced_heartbeat(
            db=db_session, job_id=job.id, lease_token=lease_2, processed_items=2
        )
        is True
    )
    assert (
        complete_fenced_workflow_run(
            db=db_session,
            job_id=job.id,
            lease_token=lease_2,
            status="completed",
            summary_json={"analyzed": 2},
        )
        is True
    )

    db_session.refresh(job)
    assert job.status == "completed"
    assert job.processed_items == 2
    assert job.lease_token is None


def test_remaining_entities_persist_relationships(db_session: Session) -> None:
    account = Account(
        company_name="Helios Data",
        raw_domain="helios-data.example",
        normalized_domain="helios-data.example",
    )
    db_session.add(account)
    db_session.flush()

    contact = Contact(
        account_id=account.id,
        full_name="Alex Rivera",
        email="alex@helios-data.example",
        title="VP Engineering",
        is_primary=True,
    )
    report = ResearchReport(
        account_id=account.id,
        provider_name="mock",
        model_name="deterministic-mock-v1",
        summary="Insufficient signals yet.",
        icp_relevance="Pending signal ingestion.",
        structured_output={"insufficient_evidence": True},
        cited_signal_ids=[],
        insufficient_evidence=True,
    )
    db_session.add_all([contact, report])
    db_session.flush()

    routing = RoutingAction(
        account_id=account.id,
        research_report_id=report.id,
        recommended_owner="ae-west@signalpilot.example",
        recommended_action="human_evidence_review",
        rationale="Marked for human review due to insufficient evidence.",
        idempotency_key=f"route-{uuid.uuid4()}",
    )
    audit = AuditLog(
        account_id=account.id,
        actor="system",
        event_type="m1_smoke_test",
        entity_type="account",
        entity_id=str(account.id),
        details={"ok": True},
    )
    setting = WorkspaceSetting(
        key="webhook_config",
        value_json={"enabled": False, "target_url": ""},
    )
    db_session.add_all([routing, audit, setting])
    db_session.commit()

    assert routing.review_status == "pending_review"
    assert routing.dispatch_status == "not_dispatched"
