"""Integration and DB-constraint tests for M4-A GTM actions and human review."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from app.models.accounts import Account
from app.models.intelligence import AccountScore, ResearchReport, RoutingAction
from app.models.operations import AuditLog
from app.services.routing_actions import (
    EVIDENCE_REVIEW_DESTINATION,
    PENDING_ROUTING_OWNER,
    materialize_actions_from_report,
)


def _create_account(
    db: Session,
    *,
    name: str = "Acme Cloud",
    domain: str = "acme-cloud.example",
) -> Account:
    account = Account(
        company_name=name,
        raw_domain=domain,
        normalized_domain=domain,
        industry="B2B SaaS",
        employee_count=450,
        country="US",
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def _create_score(db: Session, account: Account) -> AccountScore:
    score = AccountScore(
        account_id=account.id,
        total_score=82.5,
        icp_fit_score=85.0,
        signal_strength_score=80.0,
        recency_score=85.0,
        priority_tier="high",
        formula_version="v1",
        weights_used={"icp_fit": 0.4, "signal_strength": 0.4, "recency": 0.2},
        config_snapshot={"formula_version": "v1"},
        input_snapshot={"account": {"employee_count": 450}},
        reasons=["Strong ICP fit and recent signal"],
        is_current=True,
    )
    db.add(score)
    db.commit()
    db.refresh(score)
    return score


def _create_report(
    db: Session,
    account: Account,
    *,
    status: str = "completed",
    insufficient_evidence: bool = False,
    suggestions: list[dict[str, str]] | None = None,
    created_at: datetime | None = None,
) -> ResearchReport:
    if suggestions is None:
        if insufficient_evidence:
            suggestions = [
                {
                    "action_type": "human_evidence_review",
                    "priority": "medium",
                    "rationale": "Gather recent verified buying signals before outreach.",
                }
            ]
        else:
            suggestions = [
                {
                    "action_type": "ae_discovery_prep",
                    "priority": "high",
                    "rationale": "Prepare AE discovery brief focused on RevOps automation.",
                },
                {
                    "action_type": "ae_discovery_prep",
                    "priority": "low",
                    "rationale": "Second AE follow-up angle covering security compliance.",
                },
                {
                    "action_type": "sdr_research_followup",
                    "priority": "medium",
                    "rationale": "Validate stakeholder map on LinkedIn before outreach.",
                },
            ]

    report = ResearchReport(
        account_id=account.id,
        provider_name="mock",
        model_name="mock-deterministic-v1",
        status=status,
        insufficient_evidence=insufficient_evidence,
        summary="Deterministic summary for GTM action testing.",
        icp_relevance="Strong B2B SaaS fit.",
        cited_signal_ids=[],
        structured_output={
            "summary": "Deterministic summary for GTM action testing.",
            "icp_relevance": "Strong B2B SaaS fit.",
            "cited_signal_ids": [],
            "key_evidence": [],
            "insufficient_evidence": insufficient_evidence,
            "evidence_gaps": (
                [] if not insufficient_evidence else ["No recent high-confidence signals."]
            ),
            "suggested_next_actions": suggestions,
        },
        created_at=created_at or datetime.now(UTC),
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


def test_materialize_actions_idempotent_and_preserves_duplicate_action_types(
    client: TestClient,
    db_session: Session,
) -> None:
    account = _create_account(db_session)
    report = _create_report(db_session, account)

    resp1 = client.post(f"/api/accounts/{account.id}/routing-actions/from-report")
    assert resp1.status_code == 201
    body1 = resp1.json()
    assert body1["research_report_id"] == str(report.id)
    assert body1["account_id"] == str(account.id)
    assert body1["created_count"] == 3
    assert body1["existing_count"] == 0
    assert len(body1["actions"]) == 3

    # Distinct recommendations with the same action_type are both kept via positional key.
    keys = [a["idempotency_key"] for a in body1["actions"]]
    assert keys == [
        f"report:{report.id}:idx:0",
        f"report:{report.id}:idx:1",
        f"report:{report.id}:idx:2",
    ]
    assert [a["priority"] for a in body1["actions"]] == ["high", "low", "medium"]
    assert all(a["review_status"] == "pending_review" for a in body1["actions"])
    assert all(a["recommended_owner"] == PENDING_ROUTING_OWNER for a in body1["actions"])

    # Replay is idempotent: HTTP 200, zero new rows, zero extra audit logs.
    resp2 = client.post(
        f"/api/accounts/{account.id}/routing-actions/from-report",
        json={"research_report_id": str(report.id)},
    )
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["created_count"] == 0
    assert body2["existing_count"] == 3
    assert [a["id"] for a in body2["actions"]] == [a["id"] for a in body1["actions"]]

    audits = db_session.scalars(
        select(AuditLog).where(AuditLog.event_type == "routing_actions_generated")
    ).all()
    assert len(audits) == 1
    assert audits[0].details["created_count"] == 3


def test_materialize_insufficient_evidence_sets_evidence_review_destination(
    client: TestClient,
    db_session: Session,
) -> None:
    account = _create_account(db_session, name="Beta Corp", domain="beta-corp.example")
    _create_report(db_session, account, insufficient_evidence=True)

    resp = client.post(f"/api/accounts/{account.id}/routing-actions/from-report")
    assert resp.status_code == 201
    action = resp.json()["actions"][0]
    assert action["recommended_action"] == "human_evidence_review"
    assert action["recommended_owner"] == EVIDENCE_REVIEW_DESTINATION
    assert action["priority"] == "medium"


def test_materialize_rejects_non_completed_missing_and_cross_account_reports(
    client: TestClient,
    db_session: Session,
) -> None:
    acc1 = _create_account(db_session, name="Alpha Inc", domain="alpha.example")
    acc2 = _create_account(db_session, name="Gamma Inc", domain="gamma.example")
    failed_report = _create_report(db_session, acc1, status="failed")
    acc2_report = _create_report(db_session, acc2, status="completed")

    # Unknown account -> 404
    r_missing_acc = client.post(f"/api/accounts/{uuid.uuid4()}/routing-actions/from-report")
    assert r_missing_acc.status_code == 404

    # Latest report is failed -> 409
    r_failed = client.post(f"/api/accounts/{acc1.id}/routing-actions/from-report")
    assert r_failed.status_code == 409

    # Explicit failed report -> 409
    r_explicit_failed = client.post(
        f"/api/accounts/{acc1.id}/routing-actions/from-report",
        json={"research_report_id": str(failed_report.id)},
    )
    assert r_explicit_failed.status_code == 409

    # Cross-account report -> 404
    r_cross = client.post(
        f"/api/accounts/{acc1.id}/routing-actions/from-report",
        json={"research_report_id": str(acc2_report.id)},
    )
    assert r_cross.status_code == 404


def test_concurrent_materialization_is_idempotent_under_postgres(
    pg_engine,
    db_session: Session,
) -> None:
    account = _create_account(db_session, name="Parallel Co", domain="parallel.example")
    report = _create_report(db_session, account)
    account_id = account.id
    report_id = report.id

    SessionLocal = sessionmaker(
        bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    def _run_materialize() -> tuple[int, int]:
        with SessionLocal() as session:
            result = materialize_actions_from_report(
                session, account_id, research_report_id=report_id
            )
            return result.created_count, result.existing_count

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run_materialize)
        f2 = pool.submit(_run_materialize)
        c1, e1 = f1.result(timeout=10)
        c2, e2 = f2.result(timeout=10)

    db_session.expire_all()
    stored = db_session.scalars(
        select(RoutingAction).where(RoutingAction.research_report_id == report_id)
    ).all()
    assert len(stored) == 3
    assert c1 + c2 == 3
    assert (c1 == 3 and e2 == 3) or (c2 == 3 and e1 == 3) or (c1 + c2 == 3 and e1 + e2 == 3)


def test_list_filter_search_sort_pagination_and_detail(
    client: TestClient,
    db_session: Session,
) -> None:
    acc_acme = _create_account(db_session, name="Acme Robotics", domain="acme-robotics.example")
    acc_zeta = _create_account(db_session, name="Zeta Data", domain="zeta-data.example")

    t0 = datetime(2026, 12, 30, 10, 0, 0, tzinfo=UTC)
    r_acme = _create_report(
        db_session,
        acc_acme,
        suggestions=[
            {
                "action_type": "ae_discovery_prep",
                "priority": "high",
                "rationale": "Pitch Kubernetes deployment automation.",
            },
            {
                "action_type": "nurture_monitor",
                "priority": "low",
                "rationale": "Keep monitoring quarterly hiring velocity.",
            },
        ],
        created_at=t0,
    )
    r_zeta = _create_report(
        db_session,
        acc_zeta,
        insufficient_evidence=True,
        created_at=t0 + timedelta(minutes=5),
    )

    client.post(
        f"/api/accounts/{acc_acme.id}/routing-actions/from-report",
        json={"research_report_id": str(r_acme.id)},
    )
    client.post(
        f"/api/accounts/{acc_zeta.id}/routing-actions/from-report",
        json={"research_report_id": str(r_zeta.id)},
    )

    # Sort by priority desc -> high, medium, low
    r_prio_desc = client.get("/api/routing-actions?sort_by=priority&sort_dir=desc")
    assert r_prio_desc.status_code == 200
    items_desc = r_prio_desc.json()["items"]
    assert [i["priority"] for i in items_desc] == ["high", "medium", "low"]

    # Sort by priority asc -> low, medium, high
    r_prio_asc = client.get("/api/routing-actions?sort_by=priority&sort_dir=asc")
    assert r_prio_asc.status_code == 200
    assert [i["priority"] for i in r_prio_asc.json()["items"]] == ["low", "medium", "high"]

    # Search by company name & domain
    r_search = client.get("/api/routing-actions?search=Robotics")
    assert r_search.status_code == 200
    assert r_search.json()["total"] == 2

    # Filter by priority & account_id & recommended_action
    r_filtered = client.get(
        f"/api/routing-actions?account_id={acc_zeta.id}&priority=medium&recommended_action=human_evidence_review"
    )
    assert r_filtered.status_code == 200
    assert r_filtered.json()["total"] == 1
    action_id = r_filtered.json()["items"][0]["id"]

    # Pagination
    r_page = client.get("/api/routing-actions?sort_by=priority&sort_dir=desc&page=2&page_size=2")
    assert r_page.status_code == 200
    page_data = r_page.json()
    assert page_data["total"] == 3
    assert page_data["total_pages"] == 2
    assert len(page_data["items"]) == 1
    assert page_data["items"][0]["priority"] == "low"

    # Detail GET & 404
    r_detail = client.get(f"/api/routing-actions/{action_id}")
    assert r_detail.status_code == 200
    assert r_detail.json()["id"] == action_id
    assert client.get(f"/api/routing-actions/{uuid.uuid4()}").status_code == 404


def test_approve_dismiss_transitions_validation_and_score_immutability(
    client: TestClient,
    db_session: Session,
) -> None:
    account = _create_account(db_session, name="Delta Cloud", domain="delta.example")
    score = _create_score(db_session, account)
    _create_report(db_session, account)

    gen_resp = client.post(f"/api/accounts/{account.id}/routing-actions/from-report")
    assert gen_resp.status_code == 201
    actions = gen_resp.json()["actions"]
    a_approve_id = actions[0]["id"]
    a_dismiss_id = actions[1]["id"]

    # M4-A forbids override_owner and blank reviewed_by
    r_override = client.post(
        f"/api/routing-actions/{a_approve_id}/approve",
        json={"reviewed_by": "ops-lead", "override_owner": "ae-team"},
    )
    assert r_override.status_code == 422

    r_blank = client.post(
        f"/api/routing-actions/{a_approve_id}/approve",
        json={"reviewed_by": "   "},
    )
    assert r_blank.status_code == 422

    # Valid approve: transitions state without altering recommended_owner (no M4-B routing)
    r_ok = client.post(
        f"/api/routing-actions/{a_approve_id}/approve",
        json={"reviewed_by": "  Alice   Kim ", "review_notes": "Confirmed Q4 fit."},
    )
    assert r_ok.status_code == 200
    approved = r_ok.json()
    assert approved["review_status"] == "approved"
    assert approved["reviewed_by"] == "Alice Kim"
    assert approved["review_notes"] == "Confirmed Q4 fit."
    assert approved["reviewed_at"] is not None
    assert approved["recommended_owner"] == PENDING_ROUTING_OWNER

    # Invalid re-transitions -> 409
    assert (
        client.post(
            f"/api/routing-actions/{a_approve_id}/approve",
            json={"reviewed_by": "Bob"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"/api/routing-actions/{a_approve_id}/dismiss",
            json={"reviewed_by": "Bob"},
        ).status_code
        == 409
    )

    # Dismiss second action
    r_dis = client.post(
        f"/api/routing-actions/{a_dismiss_id}/dismiss",
        json={"reviewed_by": "Alice Kim", "review_notes": "Duplicate angle."},
    )
    assert r_dis.status_code == 200
    assert r_dis.json()["review_status"] == "dismissed"
    assert (
        client.post(
            f"/api/routing-actions/{a_dismiss_id}/approve",
            json={"reviewed_by": "Alice Kim"},
        ).status_code
        == 409
    )

    # Unknown action -> 404
    assert (
        client.post(
            f"/api/routing-actions/{uuid.uuid4()}/approve",
            json={"reviewed_by": "Alice"},
        ).status_code
        == 404
    )

    # Filter by review_status works
    r_app_list = client.get("/api/routing-actions?review_status=approved")
    assert r_app_list.status_code == 200
    assert r_app_list.json()["total"] == 1
    assert r_app_list.json()["items"][0]["id"] == a_approve_id

    # AuditLog records recorded cleanly
    audit_events = db_session.scalars(
        select(AuditLog)
        .where(
            AuditLog.entity_type == "routing_action",
            AuditLog.event_type.in_(["routing_action_approved", "routing_action_dismissed"]),
        )
        .order_by(AuditLog.created_at)
    ).all()
    assert len(audit_events) == 2
    assert {e.event_type for e in audit_events} == {
        "routing_action_approved",
        "routing_action_dismissed",
    }

    # M3-B AccountScore remains untouched
    db_session.expire_all()
    refreshed_score = db_session.get(AccountScore, score.id)
    assert refreshed_score is not None
    assert refreshed_score.total_score == 82.5
    assert refreshed_score.is_current is True
    assert refreshed_score.scored_at == score.scored_at


def test_db_check_constraints_and_index_enforced(db_session: Session) -> None:
    inspector = inspect(db_session.bind)
    checks = {c["name"] for c in inspector.get_check_constraints("routing_actions")}
    indexes = {idx["name"] for idx in inspector.get_indexes("routing_actions")}
    assert "ck_routing_actions_priority" in checks
    assert "ck_routing_actions_review_status" in checks
    assert "ix_routing_actions_status_priority_created" in indexes

    account = _create_account(db_session, name="Constraint Co", domain="constraint.example")

    bad_priority = RoutingAction(
        account_id=account.id,
        recommended_owner="pending-routing",
        recommended_action="ae_discovery_prep",
        priority="urgent",
        rationale="Should fail DB priority check.",
        review_status="pending_review",
    )
    db_session.add(bad_priority)
    try:
        db_session.commit()
        raise AssertionError("Expected IntegrityError for invalid priority")
    except IntegrityError:
        db_session.rollback()

    bad_status = RoutingAction(
        account_id=account.id,
        recommended_owner="pending-routing",
        recommended_action="ae_discovery_prep",
        priority="high",
        rationale="Should fail DB status check.",
        review_status="rejected",
    )
    db_session.add(bad_status)
    try:
        db_session.commit()
        raise AssertionError("Expected IntegrityError for invalid review_status")
    except IntegrityError:
        db_session.rollback()


def test_migration_0003_normalizes_preexisting_rows_on_upgrade(pg_engine) -> None:
    alembic_ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    alembic_cfg = Config(str(alembic_ini))
    alembic_cfg.set_main_option(
        "sqlalchemy.url",
        pg_engine.url.render_as_string(hide_password=False),
    )

    account_id = uuid.uuid4()
    rejected_action_id = uuid.uuid4()
    invalid_action_id = uuid.uuid4()

    try:
        command.downgrade(alembic_cfg, "0002_account_score_snapshots")

        with pg_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO accounts (id, company_name, raw_domain, normalized_domain, account_status, metadata_json) "
                    "VALUES (:id, 'Legacy Inc', 'legacy.example', 'legacy.example', 'active', '{}'::jsonb)"
                ),
                {"id": account_id},
            )
            conn.execute(
                text(
                    "INSERT INTO routing_actions (id, account_id, recommended_owner, recommended_action, rationale, review_status, dispatch_status) "
                    "VALUES (:id1, :acc_id, 'owner-a', 'legacy_act', 'r1', 'rejected', 'not_dispatched'), "
                    "(:id2, :acc_id, 'owner-b', 'legacy_act', 'r2', 'unexpected_state', 'not_dispatched')"
                ),
                {"id1": rejected_action_id, "id2": invalid_action_id, "acc_id": account_id},
            )

        command.upgrade(alembic_cfg, "head")

        with pg_engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT id, review_status, priority FROM routing_actions WHERE account_id = :acc_id"
                ),
                {"acc_id": account_id},
            ).mappings().all()
            by_id = {r["id"]: r for r in rows}
            assert by_id[rejected_action_id]["review_status"] == "dismissed"
            assert by_id[rejected_action_id]["priority"] == "medium"
            assert by_id[invalid_action_id]["review_status"] == "pending_review"
            assert by_id[invalid_action_id]["priority"] == "medium"
    finally:
        command.upgrade(alembic_cfg, "head")
        with pg_engine.begin() as conn:
            conn.execute(text("DELETE FROM routing_actions WHERE account_id = :acc_id"), {"acc_id": account_id})
            conn.execute(text("DELETE FROM accounts WHERE id = :acc_id"), {"acc_id": account_id})
