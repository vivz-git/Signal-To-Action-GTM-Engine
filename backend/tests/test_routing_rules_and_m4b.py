"""Unit, integration, concurrency, and migration tests for M4-B deterministic GTM routing."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.models.accounts import Account
from app.models.intelligence import AccountScore, ResearchReport, RoutingAction
from app.models.operations import AuditLog
from app.schemas.settings import RoutingRulesConfig
from app.services.routing_actions import route_approved_action
from app.services.routing_rules import evaluate_routing_decision
from app.services.settings import get_routing_rules, update_routing_rules


def _create_account(
    db: Session,
    *,
    name: str = "Acme Cloud",
    domain: str = "acme-cloud.example",
    employee_count: int | None = 600,
) -> Account:
    account = Account(
        company_name=name,
        raw_domain=domain,
        normalized_domain=domain,
        industry="B2B SaaS",
        employee_count=employee_count,
        country="US",
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def _create_score(
    db: Session,
    account: Account,
    *,
    priority_tier: str = "high",
    total_score: float = 84.25,
) -> AccountScore:
    score = AccountScore(
        account_id=account.id,
        total_score=total_score,
        icp_fit_score=85.0,
        signal_strength_score=82.0,
        recency_score=85.0,
        priority_tier=priority_tier,
        formula_version="v1",
        weights_used={"icp_fit": 0.4, "signal_strength": 0.4, "recency": 0.2},
        config_snapshot={"formula_version": "v1"},
        input_snapshot={"account": {"employee_count": account.employee_count}},
        reasons=["Strong ICP fit"],
        is_current=True,
    )
    db.add(score)
    db.commit()
    db.refresh(score)
    return score


def _create_approved_action(
    db: Session,
    account: Account,
    *,
    action_type: str = "ae_discovery_prep",
    priority: str = "high",
    insufficient_evidence: bool = False,
    with_report: bool = True,
    report_status: str = "completed",
    review_status: str = "approved",
) -> tuple[RoutingAction, ResearchReport | None]:
    report: ResearchReport | None = None
    if with_report:
        report = ResearchReport(
            account_id=account.id,
            provider_name="mock",
            model_name="mock-deterministic-v1",
            status=report_status,
            insufficient_evidence=insufficient_evidence,
            summary="Research summary for routing tests.",
            icp_relevance="Fits ICP target band.",
            cited_signal_ids=[],
            structured_output={
                "summary": "Research summary for routing tests.",
                "icp_relevance": "Fits ICP target band.",
                "cited_signal_ids": [],
                "key_evidence": [],
                "insufficient_evidence": insufficient_evidence,
                "evidence_gaps": (
                    ["No recent signal."] if insufficient_evidence else []
                ),
                "suggested_next_actions": [
                    {
                        "action_type": action_type,
                        "priority": priority,
                        "rationale": "Test suggested action.",
                    }
                ],
            },
        )
        db.add(report)
        db.flush()

    action = RoutingAction(
        account_id=account.id,
        research_report_id=report.id if report else None,
        recommended_owner=(
            "evidence-review-queue"
            if insufficient_evidence or action_type == "human_evidence_review"
            else "pending-routing"
        ),
        recommended_action=action_type,
        priority=priority,
        rationale="Test action rationale.",
        review_status=review_status,
        reviewed_by="reviewer-1" if review_status != "pending_review" else None,
        reviewed_at=datetime.now(UTC) if review_status != "pending_review" else None,
        idempotency_key=f"test:{uuid.uuid4()}",
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    if report is not None:
        db.refresh(report)
    return action, report


def test_pure_routing_rules_mappings_and_determinism() -> None:
    cfg = RoutingRulesConfig()

    ent = evaluate_routing_decision(
        recommended_action="ae_discovery_prep",
        employee_count=500,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="high",
        score_total=88.5,
        config=cfg,
    )
    assert ent.assigned_owner == cfg.enterprise_ae_owner
    assert ent.routing_queue == cfg.enterprise_ae_queue
    assert ent.matched_rule == "ae_enterprise_rule"
    assert ent.safeguard_triggered is False
    assert "high" in ent.explanation

    mid = evaluate_routing_decision(
        recommended_action="ae_discovery_prep",
        employee_count=499,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="medium",
        score_total=62.0,
        config=cfg,
    )
    assert mid.assigned_owner == cfg.midmarket_ae_owner
    assert mid.routing_queue == cfg.midmarket_ae_queue
    assert mid.matched_rule == "ae_midmarket_rule"
    assert mid.unknown_employee_fallback is False
    assert "medium" in mid.explanation

    unknown_emp = evaluate_routing_decision(
        recommended_action="ae_discovery_prep",
        employee_count=None,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="low",
        score_total=41.0,
        config=cfg,
    )
    assert unknown_emp.assigned_owner == cfg.midmarket_ae_owner
    assert unknown_emp.routing_queue == cfg.midmarket_ae_queue
    assert unknown_emp.matched_rule == "ae_unknown_employee_fallback"
    assert unknown_emp.unknown_employee_fallback is True
    assert "low" in unknown_emp.explanation

    sdr = evaluate_routing_decision(
        recommended_action="sdr_research_followup",
        employee_count=1500,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="medium",
        score_total=55.0,
        config=cfg,
    )
    assert sdr.assigned_owner == cfg.sdr_owner
    assert sdr.routing_queue == cfg.sdr_queue
    assert sdr.matched_rule == "sdr_followup_rule"

    nurture = evaluate_routing_decision(
        recommended_action="nurture_monitor",
        employee_count=1500,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="low",
        score_total=25.0,
        config=cfg,
    )
    assert nurture.assigned_owner == cfg.nurture_owner
    assert nurture.routing_queue == cfg.nurture_queue
    assert nurture.matched_rule == "nurture_monitor_rule"

    # Priority tier never alters destination, only explanatory context.
    ent_low_tier = evaluate_routing_decision(
        recommended_action="ae_discovery_prep",
        employee_count=500,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="low",
        score_total=30.0,
        config=cfg,
    )
    assert ent_low_tier.assigned_owner == ent.assigned_owner
    assert ent_low_tier.routing_queue == ent.routing_queue
    assert ent_low_tier.explanation != ent.explanation

    # Identical inputs yield identical outputs.
    repeat = evaluate_routing_decision(
        recommended_action="ae_discovery_prep",
        employee_count=500,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="high",
        score_total=88.5,
        config=cfg,
    )
    assert repeat == ent


def test_pure_routing_safeguards_and_fail_closed_missing_report() -> None:
    cfg = RoutingRulesConfig()

    flagged = evaluate_routing_decision(
        recommended_action="ae_discovery_prep",
        employee_count=2000,
        report_insufficient_evidence=True,
        source_report_missing=False,
        score_priority_tier="high",
        score_total=95.0,
        config=cfg,
    )
    assert flagged.safeguard_triggered is True
    assert flagged.assigned_owner == cfg.evidence_review_owner
    assert flagged.routing_queue == cfg.evidence_review_queue
    assert flagged.matched_rule == "insufficient_evidence_safeguard"

    review_act = evaluate_routing_decision(
        recommended_action="human_evidence_review",
        employee_count=2000,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="high",
        score_total=95.0,
        config=cfg,
    )
    assert review_act.safeguard_triggered is True
    assert review_act.assigned_owner == cfg.evidence_review_owner
    assert review_act.routing_queue == cfg.evidence_review_queue

    missing_report = evaluate_routing_decision(
        recommended_action="ae_discovery_prep",
        employee_count=2000,
        report_insufficient_evidence=None,
        source_report_missing=True,
        score_priority_tier="high",
        score_total=95.0,
        config=cfg,
    )
    assert missing_report.safeguard_triggered is True
    assert missing_report.source_report_missing is True
    assert missing_report.source_report_unavailable is True
    assert missing_report.assigned_owner == cfg.evidence_review_owner
    assert missing_report.routing_queue == cfg.evidence_review_queue
    assert missing_report.matched_rule == "missing_report_fail_closed_safeguard"

    unknown_action = evaluate_routing_decision(
        recommended_action="custom_experimental_action",
        employee_count=2000,
        report_insufficient_evidence=False,
        source_report_missing=False,
        score_priority_tier="high",
        score_total=95.0,
        config=cfg,
        source_report_status="completed",
    )
    assert unknown_action.safeguard_triggered is True
    assert unknown_action.assigned_owner == cfg.evidence_review_owner
    assert unknown_action.routing_queue == cfg.evidence_review_queue
    assert unknown_action.matched_rule == "unknown_action_safe_fallback"

    failed_report = evaluate_routing_decision(
        recommended_action="ae_discovery_prep",
        employee_count=2000,
        report_insufficient_evidence=None,
        source_report_missing=False,
        score_priority_tier="high",
        score_total=95.0,
        config=cfg,
        source_report_status="failed",
    )
    assert failed_report.safeguard_triggered is True
    assert failed_report.source_report_missing is False
    assert failed_report.source_report_unavailable is True
    assert failed_report.source_report_status == "failed"
    assert failed_report.source_report_unavailable_reason is not None
    assert failed_report.assigned_owner == cfg.evidence_review_owner
    assert failed_report.routing_queue == cfg.evidence_review_queue
    assert failed_report.matched_rule == "unavailable_report_fail_closed_safeguard"


@pytest.mark.parametrize(
    "colliding_field,colliding_value",
    [
        ("enterprise_ae_owner", "evidence-review-queue"),
        ("midmarket_ae_owner", "EVIDENCE-REVIEW-QUEUE"),
        ("sdr_owner", "evidence-review-queue"),
        ("nurture_owner", "evidence-review-queue"),
    ],
)
def test_routing_rules_reject_evidence_review_owner_collisions(
    client: TestClient,
    colliding_field: str,
    colliding_value: str,
) -> None:
    payload = RoutingRulesConfig().model_dump(mode="json")
    payload[colliding_field] = colliding_value
    with pytest.raises(ValidationError):
        RoutingRulesConfig.model_validate(payload)
    assert client.put("/api/settings/routing", json=payload).status_code == 422


@pytest.mark.parametrize(
    "colliding_field,colliding_value",
    [
        ("enterprise_ae_queue", "evidence_review_queue"),
        ("midmarket_ae_queue", "EVIDENCE_REVIEW_QUEUE"),
        ("sdr_queue", "evidence_review_queue"),
        ("nurture_queue", "evidence_review_queue"),
    ],
)
def test_routing_rules_reject_evidence_review_queue_collisions(
    client: TestClient,
    colliding_field: str,
    colliding_value: str,
) -> None:
    payload = RoutingRulesConfig().model_dump(mode="json")
    payload[colliding_field] = colliding_value
    with pytest.raises(ValidationError):
        RoutingRulesConfig.model_validate(payload)
    assert client.put("/api/settings/routing", json=payload).status_code == 422


def test_routing_rules_config_validation_and_settings_api(
    client: TestClient,
    db_session: Session,
    pg_engine,
) -> None:
    with pytest.raises(ValidationError):
        RoutingRulesConfig(enterprise_employee_threshold=0)
    with pytest.raises(ValidationError):
        RoutingRulesConfig(enterprise_ae_owner="   ")
    with pytest.raises(ValidationError):
        RoutingRulesConfig(rule_version="v2")  # type: ignore[arg-type]

    # GET initializes defaults cleanly
    r_get = client.get("/api/settings/routing")
    assert r_get.status_code == 200
    assert r_get.json()["config"]["enterprise_employee_threshold"] == 500

    # PUT validates & updates atomically with AuditLog
    r_bad = client.put(
        "/api/settings/routing",
        json={"enterprise_employee_threshold": 0},
    )
    assert r_bad.status_code == 422

    r_put = client.put(
        "/api/settings/routing",
        json={
            "rule_version": "v1",
            "enterprise_employee_threshold": 250,
            "enterprise_ae_owner": "ae-ent-west",
            "enterprise_ae_queue": "ent_west_queue",
            "midmarket_ae_owner": "ae-mm-west",
            "midmarket_ae_queue": "mm_west_queue",
            "sdr_owner": "sdr-core",
            "sdr_queue": "sdr_core_queue",
            "nurture_owner": "nurture-core",
            "nurture_queue": "nurture_core_queue",
            "evidence_review_owner": "evidence-review-queue",
            "evidence_review_queue": "evidence_review_queue",
        },
    )
    assert r_put.status_code == 200
    assert r_put.json()["config"]["enterprise_employee_threshold"] == 250

    audit = db_session.scalar(
        select(AuditLog).where(AuditLog.event_type == "routing_rules_updated")
    )
    assert audit is not None
    assert audit.entity_id == "routing_rules"
    assert audit.details["enterprise_employee_threshold"] == 250

    # Concurrent first-time settings initialization + upsert safety
    SessionLocal = sessionmaker(
        bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    def _update_rules(threshold: int) -> int:
        with SessionLocal() as session:
            get_routing_rules(session)
            res = update_routing_rules(
                session,
                RoutingRulesConfig(enterprise_employee_threshold=threshold),
                actor="concurrent-test",
            )
            return res.config.enterprise_employee_threshold

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_update_rules, 300)
        f2 = pool.submit(_update_rules, 400)
        assert f1.result(timeout=10) == 300
        assert f2.result(timeout=10) == 400


def test_route_requires_approved_status_and_handles_missing_and_score_immutability(
    client: TestClient,
    db_session: Session,
) -> None:
    account = _create_account(db_session, employee_count=750)
    score = _create_score(db_session, account, priority_tier="high", total_score=91.0)
    pending_action, _ = _create_approved_action(
        db_session, account, review_status="pending_review"
    )
    dismissed_action, _ = _create_approved_action(
        db_session, account, review_status="dismissed"
    )
    approved_action, _ = _create_approved_action(
        db_session, account, action_type="ae_discovery_prep", review_status="approved"
    )

    assert client.post(f"/api/routing-actions/{uuid.uuid4()}/route").status_code == 404
    assert client.post(f"/api/routing-actions/{pending_action.id}/route").status_code == 409
    assert client.post(f"/api/routing-actions/{dismissed_action.id}/route").status_code == 409

    # Route approved Enterprise AE action (no body required)
    r_ok = client.post(f"/api/routing-actions/{approved_action.id}/route")
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["recommended_owner"] == "ae-enterprise"
    assert body["routing_queue"] == "enterprise_ae_queue"
    exp = body["routing_explanation"]
    assert exp["matched_rule"] == "ae_enterprise_rule"
    assert exp["rule_version"] == "v1"
    assert exp["source_report_missing"] is False
    assert exp["inputs"]["employee_count"] == 750
    assert exp["inputs"]["score_priority_tier"] == "high"
    assert exp["inputs"]["score_total"] == 91.0
    assert exp["safeguard"]["triggered"] is False
    assert exp["rerouted"] is False

    # Audit log written atomically
    routed_audit = db_session.scalar(
        select(AuditLog).where(
            AuditLog.entity_id == str(approved_action.id),
            AuditLog.event_type == "routing_action_routed",
        )
    )
    assert routed_audit is not None
    assert routed_audit.details["assigned_owner"] == "ae-enterprise"

    # M3-B AccountScore untouched
    db_session.expire_all()
    refreshed_score = db_session.get(AccountScore, score.id)
    assert refreshed_score is not None
    assert refreshed_score.total_score == 91.0
    assert refreshed_score.scored_at == score.scored_at


def test_safeguard_and_fail_closed_missing_report_cannot_be_bypassed(
    client: TestClient,
    db_session: Session,
) -> None:
    account = _create_account(db_session, name="Enterprise Co", domain="ent.example", employee_count=3000)
    _create_score(db_session, account, priority_tier="high", total_score=96.0)

    # 1) ResearchReport.insufficient_evidence=True on ae_discovery_prep
    flag_action, _ = _create_approved_action(
        db_session,
        account,
        action_type="ae_discovery_prep",
        insufficient_evidence=True,
        review_status="approved",
    )
    # 2) human_evidence_review action even when report flag is false
    review_action, _ = _create_approved_action(
        db_session,
        account,
        action_type="human_evidence_review",
        insufficient_evidence=False,
        review_status="approved",
    )
    # 3) Missing originating ResearchReport (simulating ON DELETE SET NULL)
    missing_action, temp_report = _create_approved_action(
        db_session,
        account,
        action_type="ae_discovery_prep",
        insufficient_evidence=False,
        review_status="approved",
    )
    assert temp_report is not None
    db_session.delete(temp_report)
    db_session.commit()
    db_session.refresh(missing_action)
    assert missing_action.research_report_id is None

    # Attempting to bypass any of the three via override_owner -> 409 and unchanged state
    for safeguarded in (flag_action, review_action, missing_action):
        r_bypass = client.post(
            f"/api/routing-actions/{safeguarded.id}/route",
            json={
                "routed_by": "ops-admin",
                "override_owner": "ae-enterprise",
                "override_reason": "Try bypassing safeguard",
            },
        )
        assert r_bypass.status_code == 409

    # Valid routing keeps them strictly in evidence review
    r_flag = client.post(f"/api/routing-actions/{flag_action.id}/route")
    assert r_flag.status_code == 200
    assert r_flag.json()["recommended_owner"] == "evidence-review-queue"
    assert r_flag.json()["routing_queue"] == "evidence_review_queue"
    assert r_flag.json()["routing_explanation"]["safeguard"]["triggered"] is True

    r_missing = client.post(f"/api/routing-actions/{missing_action.id}/route")
    assert r_missing.status_code == 200
    m_body = r_missing.json()
    assert m_body["recommended_owner"] == "evidence-review-queue"
    assert m_body["routing_queue"] == "evidence_review_queue"
    assert m_body["routing_explanation"]["source_report_missing"] is True
    assert (
        m_body["routing_explanation"]["matched_rule"]
        == "missing_report_fail_closed_safeguard"
    )


def test_unknown_action_and_failed_report_fail_closed_safeguards(
    client: TestClient,
    db_session: Session,
) -> None:
    account = _create_account(
        db_session,
        name="Safeguard Co",
        domain="safeguard-co.example",
        employee_count=3000,
    )
    _create_score(db_session, account, priority_tier="high", total_score=95.0)

    # 1) Unrecognized action must be protected and reject sales-owner override with 409
    unknown_action, _ = _create_approved_action(
        db_session,
        account,
        action_type="legacy_custom_pitch",
        insufficient_evidence=False,
        review_status="approved",
    )
    r_unk_bypass = client.post(
        f"/api/routing-actions/{unknown_action.id}/route",
        json={
            "routed_by": "ops-admin",
            "override_owner": "ae-enterprise",
            "override_reason": "Attempt override on unknown action",
        },
    )
    assert r_unk_bypass.status_code == 409
    db_session.expire_all()
    unchanged_unk = db_session.get(RoutingAction, unknown_action.id)
    assert unchanged_unk is not None
    assert unchanged_unk.recommended_owner == "pending-routing"
    assert unchanged_unk.routing_queue is None

    r_unk_ok = client.post(f"/api/routing-actions/{unknown_action.id}/route")
    assert r_unk_ok.status_code == 200
    unk_body = r_unk_ok.json()
    assert unk_body["recommended_owner"] == "evidence-review-queue"
    assert unk_body["routing_queue"] == "evidence_review_queue"
    assert unk_body["routing_explanation"]["matched_rule"] == "unknown_action_safe_fallback"
    assert unk_body["routing_explanation"]["safeguard"]["triggered"] is True

    # 2) Non-completed (failed) ResearchReport must fail closed and reject overrides
    failed_report_action, _ = _create_approved_action(
        db_session,
        account,
        action_type="ae_discovery_prep",
        insufficient_evidence=False,
        report_status="failed",
        review_status="approved",
    )
    r_fail_bypass = client.post(
        f"/api/routing-actions/{failed_report_action.id}/route",
        json={
            "routed_by": "ops-admin",
            "override_owner": "ae-enterprise",
            "override_reason": "Attempt override despite failed report",
        },
    )
    assert r_fail_bypass.status_code == 409
    db_session.expire_all()
    unchanged_fail = db_session.get(RoutingAction, failed_report_action.id)
    assert unchanged_fail is not None
    assert unchanged_fail.recommended_owner == "pending-routing"
    assert unchanged_fail.routing_queue is None

    r_fail_ok = client.post(f"/api/routing-actions/{failed_report_action.id}/route")
    assert r_fail_ok.status_code == 200
    fail_body = r_fail_ok.json()
    assert fail_body["recommended_owner"] == "evidence-review-queue"
    assert fail_body["routing_queue"] == "evidence_review_queue"
    fail_exp = fail_body["routing_explanation"]
    assert fail_exp["source_report_missing"] is False
    assert fail_exp["source_report_unavailable"] is True
    assert fail_exp["source_report_status"] == "failed"
    assert "failed" in fail_exp["source_report_unavailable_reason"]
    assert fail_exp["inputs"]["research_report_status"] == "failed"
    assert fail_exp["safeguard"]["triggered"] is True
    assert fail_exp["matched_rule"] == "unavailable_report_fail_closed_safeguard"


def test_unknown_employee_fallback_manual_override_and_rerouting(
    client: TestClient,
    db_session: Session,
) -> None:
    account = _create_account(
        db_session,
        name="NoHeadcount Inc",
        domain="noheadcount.example",
        employee_count=None,
    )
    action, _ = _create_approved_action(
        db_session, account, action_type="ae_discovery_prep", review_status="approved"
    )

    # Override validation checks
    assert (
        client.post(
            f"/api/routing-actions/{action.id}/route",
            json={"routed_by": "ops", "override_owner": "ae-custom"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/routing-actions/{action.id}/route",
            json={"routed_by": "ops", "override_owner": "   ", "override_reason": "x"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/routing-actions/{action.id}/route",
            json={"routed_by": "ops", "override_reason": "orphan reason"},
        ).status_code
        == 422
    )

    # First route: unknown employee_count safely falls back to midmarket AE
    r1 = client.post(f"/api/routing-actions/{action.id}/route")
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["recommended_owner"] == "ae-midmarket"
    assert b1["routing_queue"] == "midmarket_ae_queue"
    assert b1["routing_explanation"]["matched_rule"] == "ae_unknown_employee_fallback"
    assert b1["routing_explanation"]["rerouted"] is False

    # Reroute with manual override
    r2 = client.post(
        f"/api/routing-actions/{action.id}/route",
        json={
            "routed_by": "revops-lead",
            "override_owner": "ae-named-rep",
            "override_reason": "Existing relationship with VP Eng",
        },
    )
    assert r2.status_code == 200
    b2 = r2.json()
    assert b2["recommended_owner"] == "ae-named-rep"
    assert b2["routing_queue"] == "midmarket_ae_queue"
    assert b2["routing_explanation"]["override"]["applied"] is True
    assert b2["routing_explanation"]["override"]["reason"] == "Existing relationship with VP Eng"
    assert b2["routing_explanation"]["rerouted"] is True

    # Update account employee_count + reroute WITHOUT override -> returns to deterministic rule
    account.employee_count = 1200
    db_session.commit()
    r3 = client.post(f"/api/routing-actions/{action.id}/route")
    assert r3.status_code == 200
    b3 = r3.json()
    assert b3["recommended_owner"] == "ae-enterprise"
    assert b3["routing_queue"] == "enterprise_ae_queue"
    assert b3["routing_explanation"]["matched_rule"] == "ae_enterprise_rule"
    assert b3["routing_explanation"]["override"]["applied"] is False
    assert b3["routing_explanation"]["rerouted"] is True

    rerouted_audits = db_session.scalars(
        select(AuditLog)
        .where(
            AuditLog.entity_id == str(action.id),
            AuditLog.event_type == "routing_action_rerouted",
        )
        .order_by(AuditLog.created_at)
    ).all()
    assert len(rerouted_audits) == 2
    assert rerouted_audits[1].details["previous_owner"] == "ae-named-rep"
    assert rerouted_audits[1].details["assigned_owner"] == "ae-enterprise"
    assert "previous_explanation" in rerouted_audits[1].details


def test_concurrent_route_execution_is_serialized_under_postgres(
    pg_engine,
    db_session: Session,
) -> None:
    account = _create_account(db_session, name="Race Co", domain="race.example", employee_count=600)
    action, _ = _create_approved_action(
        db_session, account, action_type="ae_discovery_prep", review_status="approved"
    )
    action_id = action.id

    SessionLocal = sessionmaker(
        bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    def _run_route() -> str:
        with SessionLocal() as session:
            out = route_approved_action(session, action_id)
            return out.recommended_owner

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run_route)
        f2 = pool.submit(_run_route)
        assert f1.result(timeout=10) == "ae-enterprise"
        assert f2.result(timeout=10) == "ae-enterprise"

    db_session.expire_all()
    audits = db_session.scalars(
        select(AuditLog).where(
            AuditLog.entity_id == str(action_id),
            AuditLog.event_type.in_(["routing_action_routed", "routing_action_rerouted"]),
        )
    ).all()
    assert len(audits) == 2
    assert {a.event_type for a in audits} == {
        "routing_action_routed",
        "routing_action_rerouted",
    }


def test_migration_0004_upgrade_and_downgrade_schema(pg_engine) -> None:
    inspector = inspect(pg_engine)
    cols = {c["name"]: c for c in inspector.get_columns("routing_actions")}
    assert "routing_queue" in cols
    assert cols["routing_queue"]["nullable"] is True
    assert "routing_explanation" in cols
    assert cols["routing_explanation"]["nullable"] is False

    alembic_ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    alembic_cfg = Config(str(alembic_ini))
    alembic_cfg.set_main_option(
        "sqlalchemy.url",
        pg_engine.url.render_as_string(hide_password=False),
    )

    try:
        command.downgrade(alembic_cfg, "0003_routing_action_reviews")
        cols_after_down = {c["name"] for c in inspect(pg_engine).get_columns("routing_actions")}
        assert "routing_queue" not in cols_after_down
        assert "routing_explanation" not in cols_after_down

        command.upgrade(alembic_cfg, "head")
        cols_after_up = {c["name"] for c in inspect(pg_engine).get_columns("routing_actions")}
        assert "routing_queue" in cols_after_up
        assert "routing_explanation" in cols_after_up
    finally:
        command.upgrade(alembic_cfg, "head")
