"""Unit and integration tests for M4-C formula-safe CSV exports."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.accounts import Account, Contact
from app.models.intelligence import AccountScore, ResearchReport, RoutingAction, Signal
from app.models.operations import AuditLog
from app.services.csv_utils import render_csv_document, sanitize_csv_cell
from app.services.exports import (
    ACCOUNT_EXPORT_HEADERS,
    RESEARCH_REPORT_EXPORT_HEADERS,
    ROUTING_ACTION_EXPORT_HEADERS,
    SIGNAL_EXPORT_HEADERS,
)


def _parse_csv(content: bytes) -> list[list[str]]:
    text = content.decode("utf-8")
    return list(csv.reader(io.StringIO(text, newline="")))


@pytest.mark.parametrize(
    "raw_value,expected",
    [
        ("=SUM(A1:A5)", "'=SUM(A1:A5)"),
        ("+cmd|' /C calc'!A0", "'+cmd|' /C calc'!A0"),
        ("-1+1", "'-1+1"),
        ("@SUM(1,1)", "'@SUM(1,1)"),
        ("   =HYPERLINK(\"https://bad.example\")", "'   =HYPERLINK(\"https://bad.example\")"),
        ("\t=1+1", "'\t=1+1"),
        ("\r\n+1+1", "'\r\n+1+1"),
        ("\x00=1+1", "'\x00=1+1"),
        ("\x0b-2*3", "'\x0b-2*3"),
        ("\x1f@SUM(A1)", "'\x1f@SUM(A1)"),
        ("\x7f=cmd", "'\x7f=cmd"),
        ("\tplain_tab", "'\tplain_tab"),
        ("Acme - Cloud + AI", "Acme - Cloud + AI"),
        (0, "0"),
        (450, "450"),
        (-12, "-12"),
        (0.95, "0.95"),
        (-3.14, "-3.14"),
        (Decimal("82.50"), "82.50"),
        (True, "true"),
        (False, "false"),
        (None, ""),
    ],
)
def test_sanitize_csv_cell_protects_formulas_and_preserves_numbers(
    raw_value: object,
    expected: str,
) -> None:
    assert sanitize_csv_cell(raw_value) == expected


def test_render_csv_document_escapes_quotes_commas_newlines_and_utf8() -> None:
    payload = render_csv_document(
        ["name", "notes", "count"],
        [['Acme, "Phoenix" Co', "Line 1\nLine 2 — München", 125]],
    )
    rows = _parse_csv(payload)
    assert len(rows) == 2
    assert rows[0] == ["name", "notes", "count"]
    assert rows[1] == ['Acme, "Phoenix" Co', "Line 1\nLine 2 — München", "125"]


@pytest.mark.parametrize(
    "endpoint,filename,expected_headers",
    [
        ("/api/exports/accounts.csv", "accounts-export.csv", ACCOUNT_EXPORT_HEADERS),
        ("/api/exports/signals.csv", "signals-export.csv", SIGNAL_EXPORT_HEADERS),
        (
            "/api/exports/research-reports.csv",
            "research-reports-export.csv",
            RESEARCH_REPORT_EXPORT_HEADERS,
        ),
        (
            "/api/exports/routing-actions.csv",
            "routing-actions-export.csv",
            ROUTING_ACTION_EXPORT_HEADERS,
        ),
    ],
)
def test_empty_exports_return_valid_csv_headers(
    client: TestClient,
    endpoint: str,
    filename: str,
    expected_headers: tuple[str, ...],
) -> None:
    resp = client.get(endpoint)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "charset=utf-8" in resp.headers["content-type"]
    assert resp.headers["content-disposition"] == f'attachment; filename="{filename}"'
    assert resp.headers["x-content-type-options"] == "nosniff"

    rows = _parse_csv(resp.content)
    assert rows == [list(expected_headers)]


def test_full_exports_contents_filters_formula_safety_and_no_db_mutation(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_super_secret_should_never_export")

    t0 = datetime(2026, 12, 28, 10, 0, 0, tzinfo=UTC)
    acc1 = Account(
        company_name='=HYPERLINK("https://evil.example"), "Quoted" Co',
        raw_domain="quoted.example",
        normalized_domain="quoted.example",
        industry="B2B SaaS",
        employee_count=750,
        country="US",
        website_url="https://quoted.example",
        account_status="active",
        metadata_json={"tier": "enterprise"},
    )
    acc2 = Account(
        company_name="Northstar, Ops\nHoldings",
        raw_domain="northstar-ops.example",
        normalized_domain="northstar-ops.example",
        industry="FinTech",
        employee_count=120,
        country="CA",
        website_url="https://northstar-ops.example",
        account_status="archived",
        metadata_json={},
    )
    db_session.add_all([acc1, acc2])
    db_session.flush()

    contact = Contact(
        account_id=acc1.id,
        full_name="Dana Rivera",
        email="dana@quoted.example",
        is_primary=True,
    )
    db_session.add(contact)

    score = AccountScore(
        account_id=acc1.id,
        total_score=88.25,
        icp_fit_score=90.0,
        signal_strength_score=85.0,
        recency_score=90.0,
        priority_tier="high",
        formula_version="v1",
        weights_used={"icp_fit": 0.4, "signal_strength": 0.4, "recency": 0.2},
        config_snapshot={"formula_version": "v1"},
        input_snapshot={"account": {"employee_count": 750}},
        reasons=["Strong fit"],
        is_current=True,
    )
    db_session.add(score)

    sig1 = Signal(
        account_id=acc1.id,
        signal_type="funding_event",
        observed_at=t0 + timedelta(days=1),
        source_url="https://quoted.example/news",
        evidence_excerpt="  =CMD|' /C calc'!A0 raised Series B, \"confirmed\"\nnext line",
        confidence=0.92,
        ingestion_source="csv",
        dedupe_hash="a" * 64,
        raw_payload={"note": "raw"},
    )
    sig2 = Signal(
        account_id=acc2.id,
        signal_type="job_posting",
        observed_at=t0,
        source_url="https://northstar-ops.example/jobs",
        evidence_excerpt="\x0b+SUM(1,2) hiring platform engineers",
        confidence=0.65,
        ingestion_source="demo",
        dedupe_hash="b" * 64,
        raw_payload={},
    )
    db_session.add_all([sig1, sig2])
    db_session.flush()

    rep1 = ResearchReport(
        account_id=acc1.id,
        provider_name="mock",
        model_name="mock-deterministic-v1",
        status="completed",
        insufficient_evidence=False,
        summary="@SUM(1,1) Strong buying readiness",
        icp_relevance="Fits US SaaS band.",
        cited_signal_ids=[str(sig1.id)],
        structured_output={
            "summary": "@SUM(1,1) Strong buying readiness",
            "icp_relevance": "Fits US SaaS band.",
            "cited_signal_ids": [str(sig1.id)],
            "key_evidence": [],
            "insufficient_evidence": False,
            "evidence_gaps": [],
            "suggested_next_actions": [
                {
                    "action_type": "ae_discovery_prep",
                    "priority": "high",
                    "rationale": "Prepare discovery brief",
                }
            ],
        },
    )
    rep2 = ResearchReport(
        account_id=acc2.id,
        provider_name="groq",
        model_name="openai/gpt-oss-120b",
        status="failed",
        insufficient_evidence=True,
        summary="Failed report placeholder.",
        icp_relevance="Unavailable.",
        cited_signal_ids=[],
        structured_output={
            "summary": "Failed report placeholder.",
            "icp_relevance": "Unavailable.",
            "cited_signal_ids": [],
            "key_evidence": [],
            "insufficient_evidence": True,
            "evidence_gaps": ["-Missing live signals"],
            "suggested_next_actions": [],
        },
        error_message="429 rate limited",
    )
    db_session.add_all([rep1, rep2])
    db_session.flush()

    act1 = RoutingAction(
        account_id=acc1.id,
        research_report_id=rep1.id,
        recommended_owner="ae-enterprise",
        recommended_action="ae_discovery_prep",
        priority="high",
        routing_queue="enterprise_ae_queue",
        routing_explanation={
            "matched_rule": "ae_enterprise_rule",
            "rule_version": "v1",
            "safeguard": {"triggered": False},
            "explanation": "Matched enterprise threshold.",
        },
        rationale="\t-1+1 Prepare executive outreach",
        review_status="approved",
        reviewed_by="alice",
        review_notes="+Approved with note",
        reviewed_at=t0 + timedelta(days=2),
        dispatch_status="not_dispatched",
        idempotency_key=f"report:{rep1.id}:idx:0",
    )
    act2 = RoutingAction(
        account_id=acc2.id,
        research_report_id=rep2.id,
        recommended_owner="evidence-review-queue",
        recommended_action="human_evidence_review",
        priority="medium",
        routing_queue="evidence_review_queue",
        routing_explanation={
            "matched_rule": "unavailable_report_fail_closed_safeguard",
            "rule_version": "v1",
            "safeguard": {"triggered": True},
            "explanation": "Fail-closed safeguard applied.",
        },
        rationale="Needs fresh verification",
        review_status="pending_review",
        dispatch_status="not_dispatched",
        idempotency_key=f"report:{rep2.id}:idx:0",
    )
    db_session.add_all([act1, act2])
    db_session.commit()

    def _table_counts() -> dict[str, int]:
        return {
            "accounts": db_session.scalar(select(func.count(Account.id))) or 0,
            "signals": db_session.scalar(select(func.count(Signal.id))) or 0,
            "scores": db_session.scalar(select(func.count(AccountScore.id))) or 0,
            "reports": db_session.scalar(select(func.count(ResearchReport.id))) or 0,
            "actions": db_session.scalar(select(func.count(RoutingAction.id))) or 0,
            "audits": db_session.scalar(select(func.count(AuditLog.id))) or 0,
        }

    counts_before = _table_counts()

    # 1. Accounts export & filters
    r_acc_all = client.get("/api/exports/accounts.csv")
    assert r_acc_all.status_code == 200
    assert "gsk_super_secret_should_never_export" not in r_acc_all.text
    acc_rows = _parse_csv(r_acc_all.content)
    assert len(acc_rows) == 3
    by_domain = {row[3]: dict(zip(acc_rows[0], row, strict=True)) for row in acc_rows[1:]}
    assert by_domain["quoted.example"]["company_name"] == '\'=HYPERLINK("https://evil.example"), "Quoted" Co'
    assert by_domain["quoted.example"]["employee_count"] == "750"
    assert by_domain["quoted.example"]["current_total_score"] == "88.25"
    assert by_domain["quoted.example"]["current_priority_tier"] == "high"
    assert by_domain["quoted.example"]["signal_count"] == "1"
    assert by_domain["quoted.example"]["contact_count"] == "1"
    assert by_domain["northstar-ops.example"]["company_name"] == "Northstar, Ops\nHoldings"

    r_acc_filt = client.get("/api/exports/accounts.csv?country=US&min_employees=500")
    assert r_acc_filt.status_code == 200
    filt_acc_rows = _parse_csv(r_acc_filt.content)
    assert len(filt_acc_rows) == 2
    assert filt_acc_rows[1][3] == "quoted.example"

    # 2. Signals export & filters
    r_sig_all = client.get("/api/exports/signals.csv")
    assert r_sig_all.status_code == 200
    sig_rows = _parse_csv(r_sig_all.content)
    assert len(sig_rows) == 3
    sig_by_id = {row[0]: dict(zip(sig_rows[0], row, strict=True)) for row in sig_rows[1:]}
    assert sig_by_id[str(sig1.id)]["evidence_excerpt"].startswith("'  =CMD")
    assert sig_by_id[str(sig1.id)]["confidence"] == "0.92"
    assert sig_by_id[str(sig1.id)]["observed_at"] == "2026-12-29T10:00:00Z"
    assert sig_by_id[str(sig2.id)]["evidence_excerpt"].startswith("'\x0b+SUM(1,2)")

    r_sig_filt = client.get(f"/api/exports/signals.csv?account_id={acc2.id}&signal_type=job_posting")
    assert r_sig_filt.status_code == 200
    assert len(_parse_csv(r_sig_filt.content)) == 2

    # 3. Research reports export & filters
    r_rep_all = client.get("/api/exports/research-reports.csv")
    assert r_rep_all.status_code == 200
    rep_rows = _parse_csv(r_rep_all.content)
    assert len(rep_rows) == 3
    rep_by_id = {row[0]: dict(zip(rep_rows[0], row, strict=True)) for row in rep_rows[1:]}
    assert rep_by_id[str(rep1.id)]["summary"] == "'@SUM(1,1) Strong buying readiness"
    assert json.loads(rep_by_id[str(rep1.id)]["cited_signal_ids"]) == [str(sig1.id)]
    assert json.loads(rep_by_id[str(rep1.id)]["suggested_next_actions"])[0]["action_type"] == "ae_discovery_prep"
    assert json.loads(rep_by_id[str(rep2.id)]["evidence_gaps"]) == ["-Missing live signals"]

    r_rep_filt = client.get("/api/exports/research-reports.csv?status=failed&insufficient_evidence=true")
    assert r_rep_filt.status_code == 200
    filt_rep_rows = _parse_csv(r_rep_filt.content)
    assert len(filt_rep_rows) == 2
    assert filt_rep_rows[1][0] == str(rep2.id)

    # 4. Routing actions export & filters
    r_act_all = client.get("/api/exports/routing-actions.csv")
    assert r_act_all.status_code == 200
    act_rows = _parse_csv(r_act_all.content)
    assert len(act_rows) == 3
    act_by_id = {row[0]: dict(zip(act_rows[0], row, strict=True)) for row in act_rows[1:]}
    assert act_by_id[str(act1.id)]["rationale"] == "'\t-1+1 Prepare executive outreach"
    assert act_by_id[str(act1.id)]["review_notes"] == "'+Approved with note"
    assert act_by_id[str(act1.id)]["routing_queue"] == "enterprise_ae_queue"
    assert act_by_id[str(act1.id)]["matched_rule"] == "ae_enterprise_rule"
    assert act_by_id[str(act1.id)]["safeguard_triggered"] == "false"
    assert json.loads(act_by_id[str(act1.id)]["routing_explanation_json"])["rule_version"] == "v1"

    r_act_filt = client.get("/api/exports/routing-actions.csv?review_status=approved&routing_queue=enterprise_ae_queue")
    assert r_act_filt.status_code == 200
    filt_act_rows = _parse_csv(r_act_filt.content)
    assert len(filt_act_rows) == 2
    assert filt_act_rows[1][0] == str(act1.id)

    # Exports must never mutate DB or create audit logs or alter scores
    assert _table_counts() == counts_before
    db_session.expire_all()
    refreshed_score = db_session.get(AccountScore, score.id)
    assert refreshed_score is not None
    assert refreshed_score.total_score == 88.25
    assert refreshed_score.scored_at == score.scored_at


def test_exports_are_not_truncated_by_api_pagination_defaults(
    client: TestClient,
    db_session: Session,
) -> None:
    accounts = [
        Account(
            company_name=f"Batch Co {i}",
            raw_domain=f"batch-{i}.example",
            normalized_domain=f"batch-{i}.example",
            employee_count=100 + i,
        )
        for i in range(25)
    ]
    db_session.add_all(accounts)
    db_session.flush()

    base_time = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)
    signals = [
        Signal(
            account_id=acc.id,
            signal_type="expansion",
            observed_at=base_time + timedelta(hours=idx),
            source_url=f"https://batch-{idx}.example/news",
            evidence_excerpt=f"Opened regional office #{idx}",
            confidence=0.8,
            ingestion_source="csv",
            dedupe_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        )
        for idx, acc in enumerate(accounts)
    ]
    db_session.add_all(signals)
    db_session.commit()

    acc_rows = _parse_csv(client.get("/api/exports/accounts.csv").content)
    sig_rows = _parse_csv(client.get("/api/exports/signals.csv").content)
    assert len(acc_rows) == 26  # 1 header + 25 accounts (> default page_size=20)
    assert len(sig_rows) == 26  # 1 header + 25 signals
