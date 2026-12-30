"""Unit and API tests for M3-A retry foundation, scoring/ICP validation, and settings persistence."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
import structlog
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.retry import RetryableError, compute_backoff_delay, execute_with_retry
from app.models.operations import AuditLog, WorkspaceSetting
from app.schemas.settings import (
    DEFAULT_SIGNAL_TYPE_WEIGHTS,
    FreshnessDampeningConfig,
    ICPProfileConfig,
    ScoringConfig,
    ScoringWeightsConfig,
    TierThresholdsConfig,
)
from app.services.settings import update_icp_profile


def test_compute_backoff_delay_bounds_and_validation() -> None:
    assert compute_backoff_delay(0, base_delay_seconds=0.5, jitter_ratio=0.0) == 0.5
    assert compute_backoff_delay(1, base_delay_seconds=0.5, jitter_ratio=0.0) == 1.0
    assert (
        compute_backoff_delay(5, base_delay_seconds=0.5, max_delay_seconds=3.0, jitter_ratio=0.0)
        == 3.0
    )
    assert (
        compute_backoff_delay(
            2, base_delay_seconds=1.0, max_delay_seconds=10.0, jitter_ratio=0.2, rng=lambda: 0.5
        )
        == 4.4
    )

    with pytest.raises(ValueError):
        compute_backoff_delay(-1)
    with pytest.raises(ValueError):
        compute_backoff_delay(0, jitter_ratio=1.5)

    for bad_num in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError):
            compute_backoff_delay(0, base_delay_seconds=bad_num)
        with pytest.raises(ValueError):
            compute_backoff_delay(0, max_delay_seconds=bad_num)
        with pytest.raises(ValueError):
            compute_backoff_delay(0, jitter_ratio=bad_num)
        with pytest.raises(ValueError):
            execute_with_retry(lambda: "ok", base_delay_seconds=bad_num)

    for bad_rng_val in (-0.01, 1.01, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            compute_backoff_delay(0, jitter_ratio=0.2, rng=lambda v=bad_rng_val: v)


def test_execute_with_retry_handles_transient_and_safe_logging() -> None:
    attempts = {"count": 0}
    sleeps: list[float] = []

    class FakeHttpError(RetryableError):
        def __init__(self, msg: str, status_code: int) -> None:
            super().__init__(msg)
            self.response = SimpleNamespace(status_code=status_code)

    def flaky() -> str:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise FakeHttpError(
                "Request failed for https://api.example/v1?key=SECRET_KEY_123",
                status_code=503,
            )
        return "ok"

    with structlog.testing.capture_logs() as captured:
        result = execute_with_retry(
            flaky,
            max_retries=3,
            base_delay_seconds=0.5,
            jitter_ratio=0.0,
            sleep_fn=sleeps.append,
            operation_name="test_flaky",
        )

    assert result == "ok"
    assert attempts["count"] == 3
    assert sleeps == [0.5, 1.0]
    assert len(captured) == 2
    for entry in captured:
        assert entry["event"] == "transient_operation_retry"
        assert entry["error_type"] == "FakeHttpError"
        assert entry["status_code"] == 503
        assert "SECRET_KEY_123" not in repr(entry)
        assert "https://api.example" not in repr(entry)

    # Non-retryable predicate fails fast on attempt 1 without sleeping
    fast_fail_sleeps: list[float] = []
    fast_fail_calls = {"count": 0}

    def permanent_error() -> None:
        fast_fail_calls["count"] += 1
        raise FakeHttpError("bad request", status_code=400)

    with pytest.raises(FakeHttpError):
        execute_with_retry(
            permanent_error,
            max_retries=3,
            should_retry=lambda exc: getattr(exc.response, "status_code", 0) >= 500,
            sleep_fn=fast_fail_sleeps.append,
        )
    assert fast_fail_calls["count"] == 1
    assert fast_fail_sleeps == []

    # Exhausting max_retries raises final transient error
    exhausted_sleeps: list[float] = []
    with pytest.raises(TimeoutError):
        execute_with_retry(
            lambda: (_ for _ in ()).throw(TimeoutError("timed out")),
            max_retries=2,
            base_delay_seconds=0.25,
            jitter_ratio=0.0,
            sleep_fn=exhausted_sleeps.append,
        )
    assert exhausted_sleeps == [0.25, 0.5]


def test_scoring_and_icp_config_validation_and_normalization() -> None:
    default_scoring = ScoringConfig()
    assert default_scoring.formula_version == "v1"
    assert sum(default_scoring.signal_type_weights.values()) == 100.0
    assert default_scoring.freshness_dampening.aging_days < default_scoring.lookback_days

    # Formula version restricted strictly to supported v1
    with pytest.raises(ValidationError):
        ScoringConfig(formula_version="v2")  # type: ignore[arg-type]

    # Top-level weights within 1e-6 normalize cleanly to exact 1.0
    near_weights = ScoringWeightsConfig(icp_fit=0.3333333, signal_strength=0.3333333, recency=0.3333333)
    assert near_weights.icp_fit + near_weights.signal_strength + near_weights.recency == 1.0

    # Values just above and below accepted tolerance (1e-6) are rejected
    with pytest.raises(ValidationError):
        ScoringWeightsConfig(icp_fit=0.400002, signal_strength=0.40, recency=0.20)
    with pytest.raises(ValidationError):
        ScoringWeightsConfig(icp_fit=0.399998, signal_strength=0.40, recency=0.20)

    # Signal-type weights within 1e-6 normalize to 100.0 (never > 100.0)
    slightly_off_sig = dict(DEFAULT_SIGNAL_TYPE_WEIGHTS)
    slightly_off_sig["funding_event"] = 20.0000005
    normalized_cfg = ScoringConfig(signal_type_weights=slightly_off_sig)
    assert sum(normalized_cfg.signal_type_weights.values()) == pytest.approx(100.0, abs=1e-12)
    assert sum(normalized_cfg.signal_type_weights.values()) <= 100.0

    # Values just above and below 1e-6 tolerance are rejected
    just_above_sig = dict(DEFAULT_SIGNAL_TYPE_WEIGHTS)
    just_above_sig["funding_event"] = 20.000002
    with pytest.raises(ValidationError):
        ScoringConfig(signal_type_weights=just_above_sig)

    just_below_sig = dict(DEFAULT_SIGNAL_TYPE_WEIGHTS)
    just_below_sig["funding_event"] = 19.999998
    with pytest.raises(ValidationError):
        ScoringConfig(signal_type_weights=just_below_sig)

    missing_type = dict(DEFAULT_SIGNAL_TYPE_WEIGHTS)
    del missing_type["partnership"]
    missing_type["funding_event"] = 25.0
    with pytest.raises(ValidationError):
        ScoringConfig(signal_type_weights=missing_type)

    unknown_type = dict(DEFAULT_SIGNAL_TYPE_WEIGHTS)
    unknown_type["unknown_signal"] = 0.0
    with pytest.raises(ValidationError):
        ScoringConfig(signal_type_weights=unknown_type)

    # Freshness buckets cannot make older_in_window unreachable
    with pytest.raises(ValidationError):
        ScoringConfig(
            lookback_days=90,
            freshness_dampening=FreshnessDampeningConfig(fresh_days=30, aging_days=90),
        )
    with pytest.raises(ValidationError):
        ScoringConfig(lookback_days=90, stale_after_days=120)
    with pytest.raises(ValidationError):
        FreshnessDampeningConfig(
            fresh_multiplier=0.5, aging_multiplier=0.8, older_in_window_multiplier=0.3
        )

    # Tier thresholds ordering
    with pytest.raises(ValidationError):
        TierThresholdsConfig(high=50.0, medium=50.0)

    # ICP normalization and employee band checks
    icp = ICPProfileConfig(
        target_industries=["  B2B   SaaS ", "b2b saas", "FinTech"],
        target_countries=["us", " uk ", "US"],
        min_employees=50,
        max_employees=500,
    )
    assert icp.target_industries == ["b2b saas", "fintech"]
    assert icp.target_countries == ["US", "UK"]

    with pytest.raises(ValidationError):
        ICPProfileConfig(min_employees=500, max_employees=100)
    with pytest.raises(ValidationError):
        ICPProfileConfig(target_industries=["   "])


def test_settings_api_defaults_persistence_and_validation(client: TestClient) -> None:
    # GET seeds and returns defaults
    icp_get = client.get("/api/settings/icp")
    assert icp_get.status_code == 200
    assert icp_get.json()["config"]["min_employees"] == 100
    assert "b2b saas" in icp_get.json()["config"]["target_industries"]

    scoring_get = client.get("/api/settings/scoring")
    assert scoring_get.status_code == 200
    assert scoring_get.json()["config"]["formula_version"] == "v1"
    assert scoring_get.json()["config"]["weights"]["icp_fit"] == 0.4
    assert sum(scoring_get.json()["config"]["signal_type_weights"].values()) == pytest.approx(100.0)

    # Unsupported formula_version rejected by API
    bad_version = client.put("/api/settings/scoring", json={"formula_version": "v2"})
    assert bad_version.status_code == 422

    # Invalid scoring weights rejected by API
    bad_put = client.put(
        "/api/settings/scoring",
        json={"weights": {"icp_fit": 0.6, "signal_strength": 0.6, "recency": 0.1}},
    )
    assert bad_put.status_code == 422

    # Valid ICP and scoring updates persist and record audit logs
    icp_put = client.put(
        "/api/settings/icp",
        json={
            "target_industries": ["DevTools", "AI Infrastructure"],
            "min_employees": 50,
            "max_employees": 1500,
            "target_countries": ["US", "CA"],
        },
    )
    assert icp_put.status_code == 200
    assert icp_put.json()["config"]["target_industries"] == ["devtools", "ai infrastructure"]
    assert client.get("/api/settings/icp").json()["config"]["max_employees"] == 1500

    custom_sig_weights = {
        "funding_event": 25.0,
        "leadership_change": 15.0,
        "expansion": 15.0,
        "job_posting": 15.0,
        "tech_stack_change": 10.0,
        "compliance_initiative": 10.0,
        "product_launch": 5.0,
        "partnership": 5.0,
    }
    scoring_put = client.put(
        "/api/settings/scoring",
        json={
            "formula_version": "v1",
            "weights": {"icp_fit": 0.45, "signal_strength": 0.35, "recency": 0.20},
            "signal_type_weights": custom_sig_weights,
            "lookback_days": 120,
            "stale_after_days": 60,
            "freshness_dampening": {
                "fresh_days": 21,
                "aging_days": 60,
                "fresh_multiplier": 1.0,
                "aging_multiplier": 0.65,
                "older_in_window_multiplier": 0.30,
            },
            "tier_thresholds": {"high": 80.0, "medium": 50.0},
        },
    )
    assert scoring_put.status_code == 200
    assert client.get("/api/settings/scoring").json()["config"]["lookback_days"] == 120

    audits = client.get("/api/audit-logs?entity_type=workspace_setting").json()
    events = {item["event_type"] for item in audits["items"]}
    assert {"icp_profile_updated", "scoring_config_updated"}.issubset(events)


def test_concurrent_first_time_setting_upsert_is_atomic(
    pg_engine, db_session: Session
) -> None:
    """Two simultaneous first-time updates for the same key must succeed cleanly."""
    assert db_session.get(WorkspaceSetting, "icp_profile") is None

    SessionFactory = sessionmaker(
        bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    barrier = threading.Barrier(2)
    errors: list[Exception] = []

    def worker(industry: str) -> None:
        with SessionFactory() as session:
            try:
                barrier.wait(timeout=5.0)
                update_icp_profile(
                    session,
                    ICPProfileConfig(target_industries=[industry], target_countries=["US"]),
                    actor=f"worker-{industry}",
                )
            except (SQLAlchemyError, threading.BrokenBarrierError) as exc:
                errors.append(exc)

    t1 = threading.Thread(target=worker, args=("FinTech",))
    t2 = threading.Thread(target=worker, args=("DevTools",))
    t1.start()
    t2.start()
    t1.join(timeout=10.0)
    t2.join(timeout=10.0)

    assert errors == []
    db_session.expire_all()
    row = db_session.get(WorkspaceSetting, "icp_profile")
    assert row is not None
    assert row.value_json["target_industries"] in (["fintech"], ["devtools"])

    audit_count = db_session.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.entity_type == "workspace_setting",
            AuditLog.entity_id == "icp_profile",
            AuditLog.event_type == "icp_profile_updated",
        )
    )
    assert audit_count == 2
