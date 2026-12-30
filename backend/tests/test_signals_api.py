"""API and service tests for Signals ingestion, SHA-256 deduplication, demo seed, and filtering."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.services.csv_utils import MAX_CSV_BYTES
from app.services.signals import compute_signal_dedupe_hash


def test_signal_dedupe_hash_is_deterministic() -> None:
    account_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    observed = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)

    h1 = compute_signal_dedupe_hash(
        account_id=account_id,
        signal_type="job_posting",
        observed_at=observed,
        source_url="https://acme-cloud.example/careers/",
        evidence_excerpt="Hiring   RevOps Lead",
    )
    h2 = compute_signal_dedupe_hash(
        account_id=account_id,
        signal_type=" JOB_POSTING ",
        observed_at=observed,
        source_url="HTTPS://ACME-CLOUD.EXAMPLE/careers",
        evidence_excerpt="hiring revops lead",
    )
    h3 = compute_signal_dedupe_hash(
        account_id=account_id,
        signal_type="job_posting",
        observed_at=observed,
        source_url="https://acme-cloud.example/careers",
        evidence_excerpt="Hiring VP Sales",
    )
    assert len(h1) == 64
    assert h1 == h2
    assert h1 != h3


def test_create_signal_validation_and_duplicate_rejection(client: TestClient) -> None:
    acc = client.post(
        "/api/accounts",
        json={"company_name": "Beacon Ledger", "domain": "beacon-ledger.example"},
    ).json()

    valid_payload = {
        "domain": "www.beacon-ledger.example",
        "signal_type": "funding_event",
        "observed_at": "2026-12-18T12:00:00Z",
        "source_url": "https://beacon-ledger.example/news/series-b",
        "evidence_excerpt": "Closed Series B round to scale GTM engineering.",
        "confidence": 0.9,
    }
    resp = client.post("/api/signals", json=valid_payload)
    assert resp.status_code == 201
    created = resp.json()
    assert created["account_id"] == acc["id"]
    assert created["normalized_domain"] == "beacon-ledger.example"

    # Re-posting same signal must return 409
    dup = client.post("/api/signals", json=valid_payload)
    assert dup.status_code == 409

    # Future date rejected
    future_date = (datetime.now(UTC) + timedelta(days=5)).isoformat()
    assert (
        client.post(
            "/api/signals",
            json={**valid_payload, "observed_at": future_date},
        ).status_code
        == 422
    )

    # Unsupported signal type rejected
    assert (
        client.post(
            "/api/signals",
            json={**valid_payload, "signal_type": "magic_telepathy"},
        ).status_code
        == 422
    )

    # Non-HTTP source_url rejected
    assert (
        client.post(
            "/api/signals",
            json={**valid_payload, "source_url": "javascript:alert(1)"},
        ).status_code
        == 422
    )


def test_import_signals_csv_sample_and_malformed_rows(client: TestClient) -> None:
    samples_dir = Path(__file__).resolve().parents[1] / "samples"
    acc_resp = client.post(
        "/api/accounts/import",
        files={"file": ("sample_accounts.csv", (samples_dir / "sample_accounts.csv").read_bytes(), "text/csv")},
    )
    assert acc_resp.status_code == 200
    assert acc_resp.json()["created_count"] == 3

    sig_resp = client.post(
        "/api/signals/import",
        files={"file": ("sample_signals.csv", (samples_dir / "sample_signals.csv").read_bytes(), "text/csv")},
    )
    assert sig_resp.status_code == 200
    assert sig_resp.json()["created_count"] == 3
    assert sig_resp.json()["error_count"] == 0

    # Upload CSV containing DB duplicate, intra-file duplicate, unknown account, bad confidence, and bad URL
    mixed_csv = (
        b"domain,signal_type,observed_at,source_url,evidence_excerpt,confidence\n"
        b"apex-telemetry.example,product_launch,2026-12-10,https://apex-telemetry.example/changelog/otel-v2,[Synthetic Sample] Released OpenTelemetry v2 collector for enterprise observability teams.,0.85\n"
        b"quartz-commerce.example,expansion,2026-12-22,https://quartz-commerce.example/press/emea,Opening EMEA sales hub in London.,0.82\n"
        b"quartz-commerce.example,expansion,2026-12-22,https://quartz-commerce.example/press/emea,Opening EMEA sales hub in London.,0.82\n"
        b"unknown-co.example,job_posting,2026-12-20,https://unknown-co.example/jobs,Hiring SDR,0.75\n"
        b"lumen-healthops.example,job_posting,2026-12-20,https://lumen-healthops.example/jobs,Hiring RevOps Manager,1.4\n"
        b"lumen-healthops.example,job_posting,2026-12-20,ftp://lumen-healthops.example/jobs,Hiring RevOps Manager,0.8\n"
    )

    mixed_resp = client.post(
        "/api/signals/import",
        files={"file": ("mixed_signals.csv", mixed_csv, "text/csv")},
    )
    assert mixed_resp.status_code == 200
    summary = mixed_resp.json()
    assert summary["total_rows"] == 6
    assert summary["created_count"] == 1
    assert summary["skipped_duplicate_count"] == 2
    assert summary["error_count"] == 3

    # Filter signals by signal_type and min_confidence
    filtered = client.get("/api/signals?signal_type=job_posting&min_confidence=0.9").json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["normalized_domain"] == "quartz-commerce.example"


def test_demo_seed_idempotency_and_pagination(client: TestClient) -> None:
    first = client.post("/api/demo/seed")
    assert first.status_code == 200
    d1 = first.json()
    assert d1["accounts_created"] == 6
    assert d1["contacts_created"] == 6
    assert d1["signals_created"] == 8

    # Second seed must be idempotent
    second = client.post("/api/demo/seed")
    assert second.status_code == 200
    d2 = second.json()
    assert d2["accounts_created"] == 0
    assert d2["accounts_existing"] == 6
    assert d2["contacts_created"] == 0
    assert d2["signals_created"] == 0
    assert d2["signals_skipped_duplicate"] == 8

    # All seeded domains must use .example
    accounts = client.get("/api/accounts?page_size=20").json()["items"]
    assert all(acc["normalized_domain"].endswith(".example") for acc in accounts)

    # Audit log recorded demo_data_seeded
    audits = client.get("/api/audit-logs?event_type=demo_data_seeded").json()
    assert audits["total"] == 2


def test_import_signals_csv_rejects_oversized_upload(client: TestClient) -> None:
    oversized = b"domain,signal_type,observed_at,source_url,evidence_excerpt,confidence\n" + (
        b"x" * MAX_CSV_BYTES
    )
    resp = client.post(
        "/api/signals/import",
        files={"file": ("huge_signals.csv", oversized, "text/csv")},
    )
    assert resp.status_code == 400
    assert "maximum allowed size" in resp.json()["detail"].lower()


def test_create_signal_with_matching_and_mismatching_account_and_domain(
    client: TestClient,
) -> None:
    acc_a = client.post(
        "/api/accounts",
        json={"company_name": "Alpha Co", "domain": "alpha-co.example"},
    ).json()
    client.post(
        "/api/accounts",
        json={"company_name": "Beta Co", "domain": "beta-co.example"},
    )

    base_payload = {
        "signal_type": "job_posting",
        "observed_at": "2026-12-20T10:00:00Z",
        "source_url": "https://alpha-co.example:8443/careers/revops",
        "evidence_excerpt": "Hiring RevOps Systems Engineer for GTM workflows.",
        "confidence": 0.88,
    }

    # Both account_id and matching domain -> succeeds
    ok_resp = client.post(
        "/api/signals",
        json={
            **base_payload,
            "account_id": acc_a["id"],
            "domain": "https://www.alpha-co.example/about",
        },
    )
    assert ok_resp.status_code == 201
    assert ok_resp.json()["account_id"] == acc_a["id"]

    # Both account_id and mismatching existing domain -> 400 client error
    mismatch_existing = client.post(
        "/api/signals",
        json={
            **base_payload,
            "account_id": acc_a["id"],
            "domain": "beta-co.example",
            "evidence_excerpt": "Different excerpt to avoid dedupe.",
        },
    )
    assert mismatch_existing.status_code == 400
    assert "does not match domain" in mismatch_existing.json()["detail"]

    # Both account_id and unknown domain -> 400 client error
    mismatch_unknown = client.post(
        "/api/signals",
        json={
            **base_payload,
            "account_id": acc_a["id"],
            "domain": "unknown-domain.example",
            "evidence_excerpt": "Another excerpt.",
        },
    )
    assert mismatch_unknown.status_code == 400
    assert "does not match domain" in mismatch_unknown.json()["detail"]

    # Malformed / out-of-range source_url ports rejected with 422
    for bad_url in (
        "https://alpha-co.example:99999/careers",
        "https://alpha-co.example:0/careers",
        "https://alpha-co.example:abc/careers",
        "https://alpha-co.example:/careers",
    ):
        bad_resp = client.post(
            "/api/signals",
            json={**base_payload, "domain": "alpha-co.example", "source_url": bad_url},
        )
        assert bad_resp.status_code == 422
