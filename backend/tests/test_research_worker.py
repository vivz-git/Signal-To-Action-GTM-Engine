"""Integration and reliability tests for M3-D PostgreSQL background research worker."""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import structlog
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.intelligence import AccountScore, ResearchReport
from app.models.operations import AuditLog, WorkflowRun
from app.schemas.research import ProviderResearchOutput, SuggestedNextAction
from app.services.ai.base import ResearchContext
from app.services.ai.groq_provider import GroqAIProvider
from app.worker import (
    WORKFLOW_HANDLERS,
    claim_next_workflow_run,
    fail_exhausted_stale_workflow_runs,
    process_claimed_job,
    run_once,
)


def _create_scored_account_with_signal(client: TestClient, domain_prefix: str) -> tuple[dict, dict, dict]:
    acc = client.post(
        "/api/accounts",
        json={
            "company_name": f"{domain_prefix.title()} Corp",
            "domain": f"{domain_prefix}.example",
            "industry": "B2B SaaS",
            "employee_count": 350,
            "country": "US",
        },
    ).json()
    sig = client.post(
        "/api/signals",
        json={
            "account_id": acc["id"],
            "signal_type": "job_posting",
            "observed_at": (datetime.now(UTC) - timedelta(days=2)).isoformat(),
            "source_url": f"https://{domain_prefix}.example/careers/revops",
            "evidence_excerpt": f"{domain_prefix}: Hiring Head of Revenue Operations.",
            "confidence": 0.9,
        },
    ).json()
    score = client.post(f"/api/accounts/{acc['id']}/score").json()
    return acc, sig, score


def test_enqueue_research_job_status_ownership_and_idempotency(
    client: TestClient, db_session: Session
) -> None:
    acc_a, _sig, _score = _create_scored_account_with_signal(client, "enqueue-a")
    acc_b = client.post(
        "/api/accounts",
        json={"company_name": "Other Corp", "domain": "enqueue-b.example"},
    ).json()

    # Unknown account -> 404 for enqueue and status
    missing_id = str(uuid.uuid4())
    assert client.post(f"/api/accounts/{missing_id}/research").status_code == 404
    assert (
        client.get(f"/api/accounts/{missing_id}/research/jobs/{uuid.uuid4()}").status_code == 404
    )

    # Blank Idempotency-Key -> 400
    blank_res = client.post(
        f"/api/accounts/{acc_a['id']}/research",
        headers={"Idempotency-Key": "   "},
    )
    assert blank_res.status_code == 400

    # Valid enqueue returns HTTP 202 with pending job metadata and safe fields only
    res = client.post(
        f"/api/accounts/{acc_a['id']}/research",
        headers={"Idempotency-Key": "req-key-alpha-1"},
    )
    assert res.status_code == 202
    job_body = res.json()
    job_id = job_body["job_id"]
    assert job_body["account_id"] == acc_a["id"]
    assert job_body["workflow_type"] == "account_research"
    assert job_body["status"] == "pending"
    assert job_body["attempt_count"] == 0
    assert job_body["max_attempts"] == 3
    assert job_body["total_items"] == 1
    assert job_body["processed_items"] == 0
    assert job_body["failed_items"] == 0
    assert job_body["result_summary"] is None
    assert "payload_json" not in job_body
    assert "lease_token" not in job_body
    assert "locked_by" not in job_body

    # Repeated request with same key returns same job without duplicate row
    replay = client.post(
        f"/api/accounts/{acc_a['id']}/research",
        headers={"Idempotency-Key": "req-key-alpha-1"},
    )
    assert replay.status_code == 202
    assert replay.json()["job_id"] == job_id
    assert db_session.scalar(select(func.count(WorkflowRun.id))) == 1

    # Reusing same Idempotency-Key for a different account returns 409 Conflict
    conflict_account = client.post(
        "/api/accounts",
        json={"company_name": "Conflict Corp", "domain": "conflict.example"},
    )
    # Use existing acc_b
    conflict_res = client.post(
        f"/api/accounts/{acc_b['id']}/research",
        headers={"Idempotency-Key": "req-key-alpha-1"},
    )
    assert conflict_res.status_code == 409
    assert conflict_account.status_code == 201

    # Reusing key associated with a different workflow_type returns 409
    other_wf = WorkflowRun(
        workflow_type="batch_scoring",
        status="pending",
        idempotency_key="other-workflow-key",
        payload_json={"account_id": acc_a["id"]},
    )
    db_session.add(other_wf)
    db_session.commit()
    wf_conflict = client.post(
        f"/api/accounts/{acc_a['id']}/research",
        headers={"Idempotency-Key": "other-workflow-key"},
    )
    assert wf_conflict.status_code == 409

    # Job status GET works for owning account and 404s for another account or wrong workflow
    status_ok = client.get(f"/api/accounts/{acc_a['id']}/research/jobs/{job_id}")
    assert status_ok.status_code == 200
    assert status_ok.json()["job_id"] == job_id
    assert client.get(f"/api/accounts/{acc_b['id']}/research/jobs/{job_id}").status_code == 404
    assert client.get(f"/api/accounts/{acc_a['id']}/research/jobs/{other_wf.id}").status_code == 404

    # Audit log linked to WorkflowRun
    enqueue_audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.workflow_run_id == uuid.UUID(job_id),
            AuditLog.event_type == "research_job_enqueued",
        )
    )
    assert enqueue_audit is not None


def test_only_one_worker_claims_pending_job_at_a_time(
    client: TestClient, db_session: Session, pg_engine
) -> None:
    acc, _sig, _score = _create_scored_account_with_signal(client, "concurrent-claim")
    res = client.post(f"/api/accounts/{acc['id']}/research")
    assert res.status_code == 202
    job_id = uuid.UUID(res.json()["job_id"])

    SessionTesting = sessionmaker(
        bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    barrier = threading.Barrier(2)
    claimed_ids: list[uuid.UUID | None] = []
    lock = threading.Lock()

    def _claim(worker_name: str) -> None:
        with SessionTesting() as worker_db:
            barrier.wait(timeout=5.0)
            job = claim_next_workflow_run(worker_db, worker_id=worker_name)
            with lock:
                claimed_ids.append(job.id if job is not None else None)

    t1 = threading.Thread(target=_claim, args=("worker-alpha",))
    t2 = threading.Thread(target=_claim, args=("worker-beta",))
    t1.start()
    t2.start()
    t1.join(timeout=10.0)
    t2.join(timeout=10.0)

    winners = [cid for cid in claimed_ids if cid is not None]
    assert winners == [job_id]
    assert claimed_ids.count(None) == 1

    db_job = db_session.get(WorkflowRun, job_id)
    assert db_job is not None
    assert db_job.status == "running"
    assert db_job.attempt_count == 1


def test_worker_executes_account_research_persists_report_and_preserves_score(
    client: TestClient, db_session: Session
) -> None:
    assert list(WORKFLOW_HANDLERS.keys()) == ["account_research"]

    acc, sig, score_before = _create_scored_account_with_signal(client, "worker-success")
    enqueue_res = client.post(f"/api/accounts/{acc['id']}/research")
    assert enqueue_res.status_code == 202
    job_id = enqueue_res.json()["job_id"]

    # Process the pending job synchronously once using test session (Mock provider default)
    ran = run_once(db_session, worker_id="worker-unit-1", settings=Settings(ai_provider="mock"))
    assert ran is True
    # Queue is now empty
    assert run_once(db_session, worker_id="worker-unit-1", settings=Settings(ai_provider="mock")) is False

    status_res = client.get(f"/api/accounts/{acc['id']}/research/jobs/{job_id}")
    assert status_res.status_code == 200
    job_body = status_res.json()
    assert job_body["status"] == "completed"
    assert job_body["attempt_count"] == 1
    assert job_body["processed_items"] == 1
    assert job_body["failed_items"] == 0
    assert job_body["started_at"] is not None
    assert job_body["completed_at"] is not None
    assert job_body["error_message"] is None
    report_id = job_body["result_summary"]["research_report_id"]
    assert report_id is not None
    assert job_body["result_summary"]["provider_name"] == "mock"

    # GET /reports unchanged and contains persisted grounded report
    reports_res = client.get(f"/api/accounts/{acc['id']}/reports").json()
    assert reports_res["total"] == 1
    assert reports_res["items"][0]["id"] == report_id
    assert reports_res["items"][0]["cited_signal_ids"] == [sig["id"]]

    # Deterministic AccountScore was NOT modified
    scores_after = client.get(f"/api/accounts/{acc['id']}/scores").json()
    assert scores_after["total"] == 1
    assert scores_after["items"][0]["id"] == score_before["id"]
    assert scores_after["items"][0]["total_score"] == score_before["total_score"]
    assert db_session.scalar(select(func.count(AccountScore.id))) == 1

    # Audit trail links research_report_generated and research_job_completed to WorkflowRun
    completed_audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.workflow_run_id == uuid.UUID(job_id),
            AuditLog.event_type == "research_job_completed",
        )
    )
    report_audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.workflow_run_id == uuid.UUID(job_id),
            AuditLog.event_type == "research_report_generated",
        )
    )
    assert completed_audit is not None
    assert report_audit is not None


def test_worker_heartbeats_and_lease_token_fencing_during_slow_ai_call(
    client: TestClient, db_session: Session, pg_engine
) -> None:
    acc, sig, _score = _create_scored_account_with_signal(client, "heartbeat-fence")
    enqueue_res = client.post(f"/api/accounts/{acc['id']}/research")
    job_id = uuid.UUID(enqueue_res.json()["job_id"])

    # 1. Verify heartbeat_at advances during slow provider call
    claimed = claim_next_workflow_run(db_session, worker_id="worker-hb", stale_lease_seconds=60)
    assert claimed is not None
    assert claimed.id == job_id
    initial_hb = claimed.heartbeat_at
    assert initial_hb is not None

    class SlowMockProvider:
        provider_name = "mock"
        model_name = "slow-mock"

        def generate_research(self, _ctx: ResearchContext) -> ProviderResearchOutput:
            time.sleep(0.25)
            return ProviderResearchOutput(
                summary="Slow provider finished grounded analysis cleanly.",
                icp_relevance="Matches B2B SaaS target segment.",
                cited_signal_ids=[uuid.UUID(sig["id"])],
                key_evidence=[],
                suggested_next_actions=[
                    SuggestedNextAction(
                        action_type="sdr_research_followup",
                        rationale="Follow up on RevOps hiring signal.",
                        priority="medium",
                    )
                ],
                insufficient_evidence=False,
                evidence_gaps=[],
            )

    SessionTesting = sessionmaker(
        bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    completed = process_claimed_job(
        db_session,
        claimed,
        provider=SlowMockProvider(),
        session_factory=SessionTesting,
        heartbeat_interval_seconds=0.05,
    )
    assert completed is True
    db_session.refresh(claimed)
    assert claimed.status == "completed"
    assert claimed.heartbeat_at is not None
    assert claimed.heartbeat_at > initial_hb

    # 2. Database fencing rollback + Worker 2 clean completion:
    # Simulate Worker 1 losing its lease mid-call while Worker 2 reclaims; Worker 1 must NOT
    # persist any ResearchReport or audit record, and must NOT overwrite Worker 2's job state.
    acc2, sig2, _ = _create_scored_account_with_signal(client, "stale-fence")
    acc2_uuid = uuid.UUID(acc2["id"])
    job2_id = uuid.UUID(client.post(f"/api/accounts/{acc2['id']}/research").json()["job_id"])
    t0 = datetime.now(UTC)

    worker1_job = claim_next_workflow_run(
        db_session, worker_id="worker-1", stale_lease_seconds=30, now=t0
    )
    assert worker1_job is not None
    lease_1 = worker1_job.lease_token
    assert lease_1 is not None
    reclaimed_state: dict[str, object] = {}

    class HijackedMidCallProvider:
        provider_name = "mock"
        model_name = "hijacked-mock"

        def generate_research(self, _ctx: ResearchContext) -> ProviderResearchOutput:
            # Worker 1 stalls past stale_lease_seconds -> Worker 2 reclaims with lease_2
            with SessionTesting() as w2_db:
                w2_job = claim_next_workflow_run(
                    w2_db,
                    worker_id="worker-2",
                    stale_lease_seconds=30,
                    now=t0 + timedelta(seconds=90),
                )
                assert w2_job is not None
                assert w2_job.id == job2_id
                assert w2_job.lease_token != lease_1
                assert w2_job.attempt_count == 2
                reclaimed_state["lease_2"] = w2_job.lease_token
            return ProviderResearchOutput(
                summary="Worker 1 late output should be rolled back.",
                icp_relevance="B2B SaaS ICP.",
                cited_signal_ids=[uuid.UUID(sig2["id"])],
                key_evidence=[],
                suggested_next_actions=[
                    SuggestedNextAction(
                        action_type="sdr_research_followup",
                        rationale="Stale worker follow-up.",
                        priority="medium",
                    )
                ],
                insufficient_evidence=False,
                evidence_gaps=[],
            )

    # Use a long heartbeat interval so final DB fencing catches the lost lease after flush.
    w1_result = process_claimed_job(
        db_session,
        worker1_job,
        provider=HijackedMidCallProvider(),
        session_factory=SessionTesting,
        heartbeat_interval_seconds=10.0,
    )
    assert w1_result is False

    # Stale Worker 1 rolled back cleanly: zero reports and zero completion/generated audits exist.
    db_session.expire_all()
    assert (
        db_session.scalar(
            select(func.count(ResearchReport.id)).where(ResearchReport.account_id == acc2_uuid)
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.account_id == acc2_uuid,
                AuditLog.event_type.in_(["research_report_generated", "research_job_completed"]),
            )
        )
        == 0
    )

    reloaded = db_session.get(WorkflowRun, job2_id)
    assert reloaded is not None
    assert reloaded.status == "running"
    assert reloaded.locked_by == "worker-2"
    assert reloaded.lease_token == reclaimed_state["lease_2"]
    assert reloaded.attempt_count == 2

    # Now current lease owner (Worker 2) executes successfully using Default Mock provider
    with SessionTesting() as w2_exec_db:
        w2_active_job = w2_exec_db.get(WorkflowRun, job2_id)
        assert w2_active_job is not None
        assert (
            process_claimed_job(
                w2_exec_db,
                w2_active_job,
                settings=Settings(ai_provider="mock"),
                session_factory=SessionTesting,
                heartbeat_interval_seconds=10.0,
            )
            is True
        )

    db_session.expire_all()
    reports_for_acc2 = db_session.scalars(
        select(ResearchReport).where(ResearchReport.account_id == acc2_uuid)
    ).all()
    assert len(reports_for_acc2) == 1
    assert reports_for_acc2[0].status == "completed"

    final_job2 = db_session.get(WorkflowRun, job2_id)
    assert final_job2 is not None
    assert final_job2.status == "completed"
    assert final_job2.processed_items == 1
    assert final_job2.lease_token is None
    assert final_job2.summary_json["research_report_id"] == str(reports_for_acc2[0].id)

    # Exactly one report_generated and one job_completed audit log exist (zero Worker 1 leaks)
    assert (
        db_session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.account_id == acc2_uuid,
                AuditLog.event_type == "research_report_generated",
            )
        )
        == 1
    )
    assert (
        db_session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.account_id == acc2_uuid,
                AuditLog.event_type == "research_job_completed",
            )
        )
        == 1
    )

    # 3. Actionable heartbeat monitor lease loss stops execution cleanly and persists zero reports
    acc3, sig3, _ = _create_scored_account_with_signal(client, "hb-lease-lost")
    acc3_uuid = uuid.UUID(acc3["id"])
    job3_id = uuid.UUID(client.post(f"/api/accounts/{acc3['id']}/research").json()["job_id"])
    t1 = datetime.now(UTC)
    w1_hb_job = claim_next_workflow_run(
        db_session, worker_id="worker-hb-1", stale_lease_seconds=30, now=t1
    )
    assert w1_hb_job is not None

    class LeaseStolenDuringHeartbeatProvider:
        provider_name = "mock"
        model_name = "hb-stolen-mock"

        def generate_research(self, _ctx: ResearchContext) -> ProviderResearchOutput:
            with SessionTesting() as steal_db:
                claim_next_workflow_run(
                    steal_db,
                    worker_id="worker-hb-2",
                    stale_lease_seconds=30,
                    now=t1 + timedelta(seconds=90),
                )
            time.sleep(0.20)
            return ProviderResearchOutput(
                summary="Late result after heartbeat observed lease loss.",
                icp_relevance="B2B SaaS ICP.",
                cited_signal_ids=[uuid.UUID(sig3["id"])],
                key_evidence=[],
                suggested_next_actions=[
                    SuggestedNextAction(
                        action_type="sdr_research_followup",
                        rationale="Follow up.",
                        priority="medium",
                    )
                ],
                insufficient_evidence=False,
                evidence_gaps=[],
            )

    with structlog.testing.capture_logs() as hb_logs:
        hb_res = process_claimed_job(
            db_session,
            w1_hb_job,
            provider=LeaseStolenDuringHeartbeatProvider(),
            session_factory=SessionTesting,
            heartbeat_interval_seconds=0.04,
        )
    assert hb_res is False
    assert any(entry.get("event") == "workflow_heartbeat_lease_lost" for entry in hb_logs)
    db_session.expire_all()
    assert (
        db_session.scalar(
            select(func.count(ResearchReport.id)).where(ResearchReport.account_id == acc3_uuid)
        )
        == 0
    )
    job3_row = db_session.get(WorkflowRun, job3_id)
    assert job3_row is not None
    assert job3_row.status == "running"
    assert job3_row.locked_by == "worker-hb-2"


def test_worker_retries_transient_errors_respects_max_attempts_and_fails_fast_on_non_retryable(
    client: TestClient, db_session: Session
) -> None:
    acc, sig, _ = _create_scored_account_with_signal(client, "retries-worker")
    sig_id = sig["id"]

    # 1. Unknown workflow type fails safely
    unknown_job = WorkflowRun(
        workflow_type="unsupported_workflow_xyz",
        status="pending",
        payload_json={"account_id": acc["id"]},
        total_items=1,
    )
    db_session.add(unknown_job)
    db_session.commit()
    assert run_once(db_session, worker_id="w-unknown") is True
    db_session.refresh(unknown_job)
    assert unknown_job.status == "failed"
    assert unknown_job.failed_items == 1
    assert "Unsupported workflow_type" in (unknown_job.error_message or "")

    # 2. Invalid payload fails safely
    bad_payload_job = WorkflowRun(
        workflow_type="account_research",
        status="pending",
        payload_json={"account_id": "not-a-uuid"},
        total_items=1,
    )
    db_session.add(bad_payload_job)
    db_session.commit()
    assert run_once(db_session, worker_id="w-badpayload") is True
    db_session.refresh(bad_payload_job)
    assert bad_payload_job.status == "failed"
    assert bad_payload_job.failed_items == 1

    # 3. Missing Groq API key / invalid 401 creds / malformed JSON fail immediately WITHOUT retrying
    job_missing_key_id = uuid.UUID(client.post(f"/api/accounts/{acc['id']}/research").json()["job_id"])
    assert (
        run_once(
            db_session,
            worker_id="w-nokey",
            settings=Settings(ai_provider="groq", groq_api_key=""),
        )
        is True
    )
    job_missing_key = db_session.get(WorkflowRun, job_missing_key_id)
    assert job_missing_key is not None
    assert job_missing_key.status == "failed"
    assert job_missing_key.attempt_count == 1

    # 401 invalid credentials with max_retries=0 fails fast on attempt 1
    auth_calls = {"count": 0}

    def auth_401(_req: httpx.Request) -> httpx.Response:
        auth_calls["count"] += 1
        return httpx.Response(401, json={"error": {"message": "Bad key"}})

    job_401_id = uuid.UUID(client.post(f"/api/accounts/{acc['id']}/research").json()["job_id"])
    run_once(
        db_session,
        worker_id="w-401",
        provider=GroqAIProvider(
            api_key="SECRET_BAD_KEY",
            max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(auth_401)),
        ),
    )
    job_401 = db_session.get(WorkflowRun, job_401_id)
    assert job_401 is not None
    assert job_401.status == "failed"
    assert job_401.attempt_count == 1
    assert auth_calls["count"] == 1
    assert "SECRET_BAD_KEY" not in (job_401.error_message or "")

    # 4. Transient 503 error schedules next_run_at retry and stops at max_attempts=2
    acc_retry, _sig_r, _score_r = _create_scored_account_with_signal(client, "retries-503")
    job_retry_id = uuid.UUID(
        client.post(f"/api/accounts/{acc_retry['id']}/research").json()["job_id"]
    )
    job_retry = db_session.get(WorkflowRun, job_retry_id)
    assert job_retry is not None
    job_retry.max_attempts = 2
    db_session.commit()

    def server_503(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": {"message": "Temporary outage"}})

    transient_groq = GroqAIProvider(
        api_key="SECRET_KEY_503",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(server_503)),
    )
    t_start = datetime.now(UTC)

    # Attempt 1 -> requeued to pending with future next_run_at; ZERO failed reports created!
    assert run_once(db_session, worker_id="w-503", provider=transient_groq, now=t_start) is True
    db_session.refresh(job_retry)
    assert job_retry.status == "pending"
    assert job_retry.attempt_count == 1
    assert job_retry.next_run_at is not None
    assert job_retry.next_run_at > t_start
    assert client.get(f"/api/accounts/{acc_retry['id']}/reports").json()["total"] == 0
    assert (
        db_session.scalar(
            select(func.count(ResearchReport.id)).where(
                ResearchReport.account_id == uuid.UUID(acc_retry["id"])
            )
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.workflow_run_id == job_retry_id,
                AuditLog.event_type == "research_report_failed",
            )
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.workflow_run_id == job_retry_id,
                AuditLog.event_type == "research_job_retry_scheduled",
            )
        )
        == 1
    )

    # Too early (before next_run_at) -> worker must NOT claim it
    assert (
        run_once(
            db_session,
            worker_id="w-503",
            provider=transient_groq,
            now=t_start + timedelta(seconds=1),
        )
        is False
    )

    # After next_run_at -> Attempt 2 hits max_attempts=2 and terminally fails with 1 failed report
    assert (
        run_once(
            db_session,
            worker_id="w-503",
            provider=transient_groq,
            now=job_retry.next_run_at + timedelta(seconds=1),
        )
        is True
    )
    db_session.refresh(job_retry)
    assert job_retry.status == "failed"
    assert job_retry.attempt_count == 2
    assert job_retry.failed_items == 1

    final_failed_reports = db_session.scalars(
        select(ResearchReport).where(
            ResearchReport.account_id == uuid.UUID(acc_retry["id"]),
            ResearchReport.status == "failed",
        )
    ).all()
    assert len(final_failed_reports) == 1
    assert job_retry.summary_json["failed_report_id"] == str(final_failed_reports[0].id)
    assert (
        db_session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.workflow_run_id == job_retry_id,
                AuditLog.event_type == "research_job_failed",
            )
        )
        == 1
    )

    # 5. Stale running job already at attempt_count == max_attempts is finalized as failed
    exhausted_stale = WorkflowRun(
        workflow_type="account_research",
        status="running",
        payload_json={"account_id": acc["id"]},
        total_items=1,
        attempt_count=3,
        max_attempts=3,
        heartbeat_at=t_start - timedelta(minutes=10),
        lease_token=uuid.uuid4(),
        locked_by="crashed-worker",
    )
    db_session.add(exhausted_stale)
    db_session.commit()
    assert fail_exhausted_stale_workflow_runs(db_session, stale_lease_seconds=120, now=t_start) == 1
    db_session.refresh(exhausted_stale)
    assert exhausted_stale.status == "failed"
    assert exhausted_stale.lease_token is None

    # Confirm invalid citation error also fails immediately without retries
    bad_citation_calls = {"count": 0}

    def bad_citation(_req: httpx.Request) -> httpx.Response:
        bad_citation_calls["count"] += 1
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "Claims referencing non-existent signal.",
                                    "icp_relevance": "Matches SaaS.",
                                    "cited_signal_ids": [str(uuid.uuid4())],
                                    "key_evidence": [],
                                    "suggested_next_actions": [
                                        {
                                            "action_type": "sdr_research_followup",
                                            "rationale": "Check signal.",
                                            "priority": "medium",
                                        }
                                    ],
                                    "insufficient_evidence": False,
                                    "evidence_gaps": [],
                                }
                            )
                        }
                    }
                ]
            },
        )

    assert sig_id is not None
    job_bad_cit_id = uuid.UUID(client.post(f"/api/accounts/{acc['id']}/research").json()["job_id"])
    run_once(
        db_session,
        worker_id="w-cit",
        provider=GroqAIProvider(
            api_key="SECRET_CIT_KEY",
            max_retries=0,
            http_client=httpx.Client(transport=httpx.MockTransport(bad_citation)),
        ),
    )
    job_bad_cit = db_session.get(WorkflowRun, job_bad_cit_id)
    assert job_bad_cit is not None
    assert job_bad_cit.status == "failed"
    assert job_bad_cit.attempt_count == 1
    assert bad_citation_calls["count"] == 1


def test_worker_groq_429_quota_exhaustion_fails_safely_without_fallback_or_secret_leak(
    client: TestClient, db_session: Session
) -> None:
    acc, _sig, _score = _create_scored_account_with_signal(client, "groq-quota-worker")
    job_id = uuid.UUID(client.post(f"/api/accounts/{acc['id']}/research").json()["job_id"])

    groq_calls = {"count": 0}

    def quota_429(_req: httpx.Request) -> httpx.Response:
        groq_calls["count"] += 1
        return httpx.Response(429, json={"error": {"message": "Free tier quota exceeded"}})

    limited_groq = GroqAIProvider(
        api_key="SECRET_GROQ_QUOTA_KEY",
        model_name="openai/gpt-oss-120b",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(quota_429)),
    )

    with structlog.testing.capture_logs() as logs:
        ran = run_once(db_session, worker_id="worker-groq-429", provider=limited_groq)

    assert ran is True
    # Only 1 call attempted; no retry multiplication and no fallback to any other provider
    assert groq_calls["count"] == 1
    assert "SECRET_GROQ_QUOTA_KEY" not in repr(logs)

    status_res = client.get(f"/api/accounts/{acc['id']}/research/jobs/{job_id}").json()
    assert status_res["status"] == "failed"
    assert status_res["attempt_count"] == 1
    assert status_res["failed_items"] == 1
    assert "429" in (status_res["error_message"] or "")
    assert "SECRET_GROQ_QUOTA_KEY" not in (status_res["error_message"] or "")

    failed_report = db_session.scalar(
        select(ResearchReport).where(
            ResearchReport.account_id == uuid.UUID(acc["id"]),
            ResearchReport.status == "failed",
        )
    )
    assert failed_report is not None
    assert failed_report.provider_name == "groq"
    assert status_res["result_summary"]["failed_report_id"] == str(failed_report.id)


def test_fail_exhausted_stale_workflow_runs_audits_only_finalized_jobs(
    client: TestClient, db_session: Session
) -> None:
    acc, _sig, _score = _create_scored_account_with_signal(client, "stale-audit")
    now = datetime.now(UTC)

    # 1. Exhausted stale job -> should transition to failed with one matching AuditLog
    exhausted_stale = WorkflowRun(
        workflow_type="account_research",
        status="running",
        payload_json={"account_id": acc["id"], "sensitive_token": "DO_NOT_LEAK"},
        total_items=1,
        attempt_count=3,
        max_attempts=3,
        heartbeat_at=now - timedelta(minutes=10),
        lease_token=uuid.uuid4(),
        locked_by="crashed-worker",
    )
    # 2. Non-stale running job at max_attempts -> must remain running with zero audit logs
    fresh_at_max = WorkflowRun(
        workflow_type="account_research",
        status="running",
        payload_json={"account_id": acc["id"]},
        total_items=1,
        attempt_count=3,
        max_attempts=3,
        heartbeat_at=now - timedelta(seconds=10),
        lease_token=uuid.uuid4(),
        locked_by="active-worker",
    )
    # 3. Stale running job below max_attempts -> must NOT be failed by exhausted sweep
    stale_below_max = WorkflowRun(
        workflow_type="account_research",
        status="running",
        payload_json={"account_id": acc["id"]},
        total_items=1,
        attempt_count=1,
        max_attempts=3,
        heartbeat_at=now - timedelta(minutes=10),
        lease_token=uuid.uuid4(),
        locked_by="stalled-worker",
    )
    db_session.add_all([exhausted_stale, fresh_at_max, stale_below_max])
    db_session.commit()

    finalized_count = fail_exhausted_stale_workflow_runs(
        db_session, stale_lease_seconds=120, now=now
    )
    assert finalized_count == 1

    # Re-running immediately must finalize 0 rows and create 0 additional audit logs
    assert (
        fail_exhausted_stale_workflow_runs(db_session, stale_lease_seconds=120, now=now) == 0
    )

    db_session.refresh(exhausted_stale)
    db_session.refresh(fresh_at_max)
    db_session.refresh(stale_below_max)

    assert exhausted_stale.status == "failed"
    assert exhausted_stale.failed_items == 1
    assert exhausted_stale.lease_token is None
    assert exhausted_stale.locked_by is None
    assert exhausted_stale.completed_at is not None

    assert fresh_at_max.status == "running"
    assert stale_below_max.status == "running"

    exhausted_audits = db_session.scalars(
        select(AuditLog).where(AuditLog.workflow_run_id == exhausted_stale.id)
    ).all()
    assert len(exhausted_audits) == 1
    audit = exhausted_audits[0]
    assert audit.actor == "worker"
    assert audit.event_type == "research_job_failed"
    assert audit.entity_type == "workflow_run"
    assert audit.entity_id == str(exhausted_stale.id)
    assert audit.workflow_run_id == exhausted_stale.id
    assert audit.details["workflow_type"] == "account_research"
    assert audit.details["attempt_count"] == 3
    assert audit.details["max_attempts"] == 3
    assert "expired" in str(audit.details["error"]).lower()
    assert "DO_NOT_LEAK" not in repr(audit.details)
    assert "sensitive_token" not in audit.details

    # Non-stale and below-max jobs received zero failure audit records
    assert (
        db_session.scalar(
            select(func.count(AuditLog.id)).where(
                AuditLog.workflow_run_id.in_([fresh_at_max.id, stale_below_max.id])
            )
        )
        == 0
    )


def test_worker_failure_audit_handles_nonexistent_account_uuid(
    db_session: Session,
) -> None:
    missing_account_id = uuid.uuid4()
    other_missing_id = uuid.uuid4()
    now = datetime.now(UTC)

    # 1. Pending account_research job referencing a syntactically valid nonexistent account UUID
    pending_missing_job = WorkflowRun(
        workflow_type="account_research",
        status="pending",
        payload_json={"account_id": str(missing_account_id)},
        total_items=1,
    )
    db_session.add(pending_missing_job)
    db_session.commit()

    assert run_once(db_session, worker_id="w-missing-acct", now=now) is True
    db_session.refresh(pending_missing_job)
    assert pending_missing_job.status == "failed"
    assert pending_missing_job.failed_items == 1
    assert "not found" in (pending_missing_job.error_message or "").lower()

    active_audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.workflow_run_id == pending_missing_job.id,
            AuditLog.event_type == "research_job_failed",
        )
    )
    assert active_audit is not None
    assert active_audit.account_id is None
    assert active_audit.workflow_run_id == pending_missing_job.id

    # 2. Exhausted stale running job referencing a nonexistent account UUID
    stale_missing_job = WorkflowRun(
        workflow_type="account_research",
        status="running",
        payload_json={"account_id": str(other_missing_id)},
        total_items=1,
        attempt_count=3,
        max_attempts=3,
        heartbeat_at=now - timedelta(minutes=10),
        lease_token=uuid.uuid4(),
        locked_by="crashed-worker",
    )
    db_session.add(stale_missing_job)
    db_session.commit()

    assert fail_exhausted_stale_workflow_runs(db_session, stale_lease_seconds=120, now=now) == 1
    db_session.refresh(stale_missing_job)
    assert stale_missing_job.status == "failed"
    assert stale_missing_job.failed_items == 1
    assert stale_missing_job.lease_token is None

    stale_audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.workflow_run_id == stale_missing_job.id,
            AuditLog.event_type == "research_job_failed",
        )
    )
    assert stale_audit is not None
    assert stale_audit.account_id is None
    assert stale_audit.workflow_run_id == stale_missing_job.id
