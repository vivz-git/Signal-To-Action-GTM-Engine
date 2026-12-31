"""Unit, transaction, migration, and API tests for M4-D webhook event outbox."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from alembic import command
from app.models.accounts import Account, Contact
from app.models.intelligence import AccountScore, ResearchReport, RoutingAction
from app.models.operations import AuditLog, WebhookEvent
from app.schemas.routing import RoutingActionReviewRequest
from app.services import routing_actions as routing_actions_svc
from app.services.routing_actions import approve_routing_action
from app.services.webhook_events import record_routing_action_event


def _seed_account_with_report(
    db: Session,
    *,
    name: str = "Acme Cloud",
    domain: str = "acme-cloud.example",
    employee_count: int = 800,
) -> tuple[Account, AccountScore, ResearchReport]:
    account = Account(
        company_name=name,
        raw_domain=domain,
        normalized_domain=domain,
        industry="B2B SaaS",
        employee_count=employee_count,
        country="US",
    )
    db.add(account)
    db.flush()

    contact = Contact(
        account_id=account.id,
        full_name="Morgan Lee",
        email="morgan.lee@acme-cloud.example",
        is_primary=True,
    )
    db.add(contact)

    score = AccountScore(
        account_id=account.id,
        total_score=86.5,
        icp_fit_score=90.0,
        signal_strength_score=82.0,
        recency_score=88.0,
        priority_tier="high",
        formula_version="v1",
        weights_used={"icp_fit": 0.4, "signal_strength": 0.4, "recency": 0.2},
        config_snapshot={"formula_version": "v1"},
        input_snapshot={"account": {"employee_count": employee_count}},
        reasons=["Strong ICP fit"],
        is_current=True,
    )
    db.add(score)

    report = ResearchReport(
        account_id=account.id,
        provider_name="mock",
        model_name="mock-deterministic-v1",
        status="completed",
        insufficient_evidence=False,
        summary="Strong enterprise expansion signals.",
        icp_relevance="Matches US B2B SaaS ICP.",
        cited_signal_ids=[],
        structured_output={
            "summary": "Strong enterprise expansion signals.",
            "icp_relevance": "Matches US B2B SaaS ICP.",
            "cited_signal_ids": [],
            "key_evidence": [],
            "insufficient_evidence": False,
            "evidence_gaps": [],
            "suggested_next_actions": [
                {
                    "action_type": "ae_discovery_prep",
                    "priority": "high",
                    "rationale": "Prepare discovery brief for enterprise expansion.",
                },
                {
                    "action_type": "sdr_research_followup",
                    "priority": "medium",
                    "rationale": "Verify champion mapping before sequence.",
                },
            ],
        },
    )
    db.add(report)
    db.commit()
    db.refresh(account)
    db.refresh(score)
    db.refresh(report)
    return account, score, report


def test_full_routing_action_lifecycle_emits_outbox_events_and_no_pii_or_secrets(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_must_never_leak_to_webhook_events")
    account, score, report = _seed_account_with_report(db_session)

    # 1. Materialize (created) + idempotent replay emits created events ONLY once per new action
    r_mat1 = client.post(
        f"/api/accounts/{account.id}/routing-actions/from-report",
        json={"research_report_id": str(report.id)},
    )
    assert r_mat1.status_code == 201
    actions = r_mat1.json()["actions"]
    a1_id, a2_id = actions[0]["id"], actions[1]["id"]

    r_mat2 = client.post(
        f"/api/accounts/{account.id}/routing-actions/from-report",
        json={"research_report_id": str(report.id)},
    )
    assert r_mat2.status_code == 200

    created_events = db_session.scalars(
        select(WebhookEvent).where(WebhookEvent.event_type == "routing_action.created")
    ).all()
    assert len(created_events) == 2
    assert {e.idempotency_key for e in created_events} == {
        f"routing_action:{a1_id}:created:v1",
        f"routing_action:{a2_id}:created:v1",
    }

    # 2. Approve first action, dismiss second action
    assert (
        client.post(
            f"/api/routing-actions/{a1_id}/approve",
            json={"reviewed_by": "Alice Operator", "review_notes": "Sensitive note"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/routing-actions/{a2_id}/dismiss",
            json={"reviewed_by": "Alice Operator", "review_notes": "Dismiss note"},
        ).status_code
        == 200
    )

    # 3. Route first action, then reroute twice (initial routed -> rerouted #1 -> rerouted #2)
    r_routed = client.post(
        f"/api/routing-actions/{a1_id}/route",
        json={"routed_by": "RevOps Operator"},
    )
    assert r_routed.status_code == 200
    r_rerouted1 = client.post(
        f"/api/routing-actions/{a1_id}/route",
        json={
            "routed_by": "RevOps Operator",
            "override_owner": "ae-custom-rep",
            "override_reason": "Executive sponsor match",
        },
    )
    assert r_rerouted1.status_code == 200
    r_rerouted2 = client.post(
        f"/api/routing-actions/{a1_id}/route",
        json={"routed_by": "RevOps Operator"},
    )
    assert r_rerouted2.status_code == 200

    all_events = db_session.scalars(
        select(WebhookEvent).order_by(WebhookEvent.created_at, WebhookEvent.id)
    ).all()
    assert [e.event_type for e in all_events] == [
        "routing_action.created",
        "routing_action.created",
        "routing_action.approved",
        "routing_action.dismissed",
        "routing_action.routed",
        "routing_action.rerouted",
        "routing_action.rerouted",
    ]
    a1_events = [e for e in all_events if e.aggregate_id == a1_id]
    assert [e.idempotency_key for e in a1_events] == [
        f"routing_action:{a1_id}:created:v1",
        f"routing_action:{a1_id}:approved:v1",
        f"routing_action:{a1_id}:routed:v1",
        f"routing_action:{a1_id}:rerouted:1:v1",
        f"routing_action:{a1_id}:rerouted:2:v1",
    ]

    # Verify minimal payload contents and zero PII/secrets
    routed_evt = a1_events[2]
    assert routed_evt.event_version == "v1"
    assert routed_evt.payload_json["routing_action"]["recommended_owner"] == "ae-enterprise"
    assert routed_evt.payload_json["routing_action"]["routing_queue"] == "enterprise_ae_queue"
    assert routed_evt.payload_json["routing_action"]["matched_rule"] == "ae_enterprise_rule"
    reroute_1_evt = a1_events[3]
    reroute_2_evt = a1_events[4]
    assert reroute_1_evt.payload_json["routing_action"]["recommended_owner"] == "ae-custom-rep"
    assert reroute_2_evt.payload_json["routing_action"]["recommended_owner"] == "ae-enterprise"

    serialized_all = json.dumps([e.payload_json for e in all_events])
    assert "gsk_secret_must_never_leak_to_webhook_events" not in serialized_all
    assert "morgan.lee@acme-cloud.example" not in serialized_all
    assert "Alice Operator" not in serialized_all
    assert "Sensitive note" not in serialized_all
    assert "RevOps Operator" not in serialized_all

    # Deterministic score remains untouched
    db_session.expire_all()
    refreshed_score = db_session.get(AccountScore, score.id)
    assert refreshed_score is not None
    assert refreshed_score.total_score == 86.5
    assert refreshed_score.scored_at == score.scored_at


def test_webhook_event_rolls_back_atomically_on_transaction_failure(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account, _, _ = _seed_account_with_report(
        db_session, name="Rollback Co", domain="rollback.example"
    )
    action = RoutingAction(
        account_id=account.id,
        recommended_owner="pending-routing",
        recommended_action="ae_discovery_prep",
        priority="high",
        rationale="Test rollback",
        review_status="pending_review",
        idempotency_key=f"rollback:{uuid.uuid4()}",
    )
    db_session.add(action)
    db_session.commit()
    db_session.refresh(action)

    # Simulate failure right before commit after record_routing_action_event runs
    original_commit = db_session.commit

    def _failing_commit() -> None:
        raise RuntimeError("simulated commit failure")

    monkeypatch.setattr(db_session, "commit", _failing_commit)
    with pytest.raises(RuntimeError, match="simulated commit failure"):
        approve_routing_action(
            db_session,
            action.id,
            RoutingActionReviewRequest(reviewed_by="ops"),
        )
    monkeypatch.setattr(db_session, "commit", original_commit)
    db_session.rollback()

    db_session.expire_all()
    refreshed = db_session.get(RoutingAction, action.id)
    assert refreshed is not None
    assert refreshed.review_status == "pending_review"
    assert (
        db_session.scalar(
            select(func.count(WebhookEvent.id)).where(
                WebhookEvent.aggregate_id == str(action.id)
            )
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count(AuditLog.id)).where(AuditLog.entity_id == str(action.id))
        )
        == 0
    )

    # Also verify duplicate emission with the same idempotency_key is idempotent
    action2 = RoutingAction(
        account_id=account.id,
        recommended_owner="pending-routing",
        recommended_action="sdr_research_followup",
        priority="medium",
        rationale="Duplicate idempotency test",
        review_status="pending_review",
        idempotency_key=f"idem:{uuid.uuid4()}",
    )
    db_session.add(action2)
    db_session.flush()
    e1 = record_routing_action_event(
        db_session, action=action2, event_type="routing_action.created"
    )
    e2 = record_routing_action_event(
        db_session, action=action2, event_type="routing_action.created"
    )
    db_session.commit()
    assert e1.id == e2.id
    assert (
        db_session.scalar(
            select(func.count(WebhookEvent.id)).where(
                WebhookEvent.aggregate_id == str(action2.id)
            )
        )
        == 1
    )
    assert routing_actions_svc is not None


def test_webhook_events_read_apis_filter_paginate_and_detail(
    client: TestClient,
    db_session: Session,
) -> None:
    acc1, _, rep1 = _seed_account_with_report(
        db_session, name="Alpha Corp", domain="alpha-evt.example", employee_count=700
    )
    acc2, _, rep2 = _seed_account_with_report(
        db_session, name="Beta Corp", domain="beta-evt.example", employee_count=200
    )

    a1 = client.post(
        f"/api/accounts/{acc1.id}/routing-actions/from-report",
        json={"research_report_id": str(rep1.id)},
    ).json()["actions"][0]["id"]
    a2 = client.post(
        f"/api/accounts/{acc2.id}/routing-actions/from-report",
        json={"research_report_id": str(rep2.id)},
    ).json()["actions"][0]["id"]
    client.post(f"/api/routing-actions/{a1}/approve", json={"reviewed_by": "ops"})
    client.post(f"/api/routing-actions/{a1}/route")
    client.post(f"/api/routing-actions/{a2}/dismiss", json={"reviewed_by": "ops"})

    # All events paginated (4 created + 1 approved + 1 routed + 1 dismissed = 7)
    r_all = client.get("/api/webhook-events?page=1&page_size=4")
    assert r_all.status_code == 200
    d_all = r_all.json()
    assert d_all["total"] == 7
    assert d_all["total_pages"] == 2
    assert len(d_all["items"]) == 4

    r_page2 = client.get("/api/webhook-events?page=2&page_size=4")
    assert r_page2.status_code == 200
    assert len(r_page2.json()["items"]) == 3

    # Filter by event_type
    r_routed = client.get("/api/webhook-events?event_type=routing_action.routed")
    assert r_routed.status_code == 200
    assert r_routed.json()["total"] == 1
    event_id = r_routed.json()["items"][0]["id"]

    # Filter by account_id & aggregate_type & aggregate_id
    r_acc2 = client.get(
        f"/api/webhook-events?account_id={acc2.id}&aggregate_type=routing_action&aggregate_id={a2}"
    )
    assert r_acc2.status_code == 200
    assert r_acc2.json()["total"] == 2

    # Invalid event_type rejected with 422
    assert client.get("/api/webhook-events?event_type=invalid.type").status_code == 422

    # Detail lookup & 404
    r_detail = client.get(f"/api/webhook-events/{event_id}")
    assert r_detail.status_code == 200
    assert r_detail.json()["id"] == event_id
    assert r_detail.json()["event_type"] == "routing_action.routed"
    assert client.get(f"/api/webhook-events/{uuid.uuid4()}").status_code == 404


def test_webhook_events_db_constraints_and_migration_0005(pg_engine, db_session: Session) -> None:
    inspector = inspect(pg_engine)
    assert "webhook_events" in set(inspector.get_table_names())
    checks = {c["name"] for c in inspector.get_check_constraints("webhook_events")}
    indexes = {idx["name"] for idx in inspector.get_indexes("webhook_events")}
    assert "ck_webhook_events_version" in checks
    assert "ck_webhook_events_type" in checks
    assert "ix_webhook_events_idempotency_key" in indexes
    assert "ix_webhook_events_aggregate" in indexes
    assert "ix_webhook_events_account_created" in indexes
    assert "ix_webhook_events_created_at_desc" in indexes

    # DB enforces allowed event_type & event_version
    bad_evt = WebhookEvent(
        event_type="invalid.event",
        event_version="v1",
        aggregate_type="routing_action",
        aggregate_id="x",
        payload_json={},
        idempotency_key="bad-type",
    )
    db_session.add(bad_evt)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    bad_ver = WebhookEvent(
        event_type="routing_action.created",
        event_version="v2",
        aggregate_type="routing_action",
        aggregate_id="x",
        payload_json={},
        idempotency_key="bad-ver",
    )
    db_session.add(bad_ver)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Migration 0005 downgrade and upgrade round-trip
    alembic_ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    alembic_cfg = Config(str(alembic_ini))
    alembic_cfg.set_main_option(
        "sqlalchemy.url",
        pg_engine.url.render_as_string(hide_password=False),
    )
    try:
        command.downgrade(alembic_cfg, "0004_routing_queue_explanation")
        assert "webhook_events" not in set(inspect(pg_engine).get_table_names())
        command.upgrade(alembic_cfg, "head")
        assert "webhook_events" in set(inspect(pg_engine).get_table_names())
    finally:
        command.upgrade(alembic_cfg, "head")
