"""Unit and integration tests for M3-B deterministic scoring engine, snapshots, and APIs."""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.models.intelligence import AccountScore
from app.models.operations import AuditLog
from app.schemas.settings import ICPProfileConfig, ScoringConfig
from app.schemas.signals import ALLOWED_SIGNAL_TYPES
from app.services.account_scoring import score_and_persist_account
from app.services.scoring import (
    AccountScoringInput,
    SignalScoringInput,
    score_account,
)

BASE_TIME = datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)


def _make_account(
    *,
    industry: str | None = "B2B SaaS",
    employee_count: int | None = 500,
    country: str | None = "US",
) -> AccountScoringInput:
    return AccountScoringInput(
        account_id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        company_name="Acme Cloud",
        industry=industry,
        employee_count=employee_count,
        country=country,
    )


def test_icp_matching_industry_employees_country_and_missing_attributes() -> None:
    icp = ICPProfileConfig(
        target_industries=["b2b saas", "cybersecurity"],
        min_employees=100,
        max_employees=2000,
        target_countries=["US", "CA"],
    )
    scoring = ScoringConfig()

    # Exact industry (punctuation/case normalized) + in-band employees + target country = 100
    exact = score_account(
        account=_make_account(industry="  B2B - SaaS!! ", employee_count=100, country="us"),
        signals=[],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert exact.icp_fit_score == 100.0

    # Partial token overlap >= 0.5 ("Enterprise SaaS" vs "b2b saas" -> 1/2 = 0.5 -> +20)
    partial = score_account(
        account=_make_account(industry="Enterprise SaaS", employee_count=2000, country="CA"),
        signals=[],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert partial.icp_fit_score == 80.0  # 20 + 35 + 25

    # Token overlap < 0.5 ("Global Enterprise Cloud Software" vs "b2b saas" -> 0)
    # Near-band low: floor(0.5 * 100) = 50 -> +18
    near_low = score_account(
        account=_make_account(
            industry="Global Enterprise Cloud Software", employee_count=50, country="US"
        ),
        signals=[],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert near_low.icp_fit_score == 43.0  # 0 + 18 + 25

    # Near-band high: 2 * 2000 = 4000 -> +18
    near_high = score_account(
        account=_make_account(industry="Retail", employee_count=4000, country="UK"),
        signals=[],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert near_high.icp_fit_score == 18.0  # 0 + 18 + 0

    # Outside near band (49 and 4001) -> +5
    outside_low = score_account(
        account=_make_account(industry="Retail", employee_count=49, country="UK"),
        signals=[],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    outside_high = score_account(
        account=_make_account(industry="Retail", employee_count=4001, country="UK"),
        signals=[],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert outside_low.icp_fit_score == 5.0
    assert outside_high.icp_fit_score == 5.0

    # All missing -> 0
    missing = score_account(
        account=_make_account(industry=None, employee_count=None, country=None),
        signals=[],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert missing.icp_fit_score == 0.0
    assert missing.total_score == 0.0
    assert missing.priority_tier == "Low"


def test_signal_strength_caps_freshness_buckets_and_future_exclusion() -> None:
    icp = ICPProfileConfig()
    scoring = ScoringConfig()
    acc = _make_account()

    # Multiple signals of same type cap at type budget (funding_event = 20.0)
    capped = score_account(
        account=acc,
        signals=[
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
                signal_type="funding_event",
                confidence=0.9,
                observed_at=BASE_TIME - timedelta(days=5),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
                signal_type="funding_event",
                confidence=0.8,
                observed_at=BASE_TIME - timedelta(days=10),
            ),
            # Future-dated signal must be excluded from both signal strength and recency
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000003"),
                signal_type="leadership_change",
                confidence=1.0,
                observed_at=BASE_TIME + timedelta(days=1),
            ),
        ],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert capped.signal_strength_score == 20.0
    assert capped.recency_score == 100.0  # newest valid is 5 days, not future signal
    assert capped.input_snapshot["excluded_future_signal_ids"] == [
        "00000000-0000-0000-0000-000000000003"
    ]
    assert sum(
        s["contribution_to_signal_strength"] for s in capped.input_snapshot["signals"]
    ) == pytest.approx(20.0, abs=0.02)

    # Freshness bucket boundaries (fresh=30, aging=90, lookback=180)
    buckets = [
        (30.0, 1.0, 20.0),  # <= 30d -> 1.0 * 20.0
        (30.01, 0.70, 14.0),  # > 30d and <= 90d -> 0.70 * 20.0
        (90.0, 0.70, 14.0),
        (90.01, 0.35, 7.0),  # > 90d and <= 180d -> 0.35 * 20.0
        (180.0, 0.35, 7.0),
        (180.01, 0.0, 0.0),  # > 180d -> excluded from signal strength
    ]
    for age_days, expected_mult, expected_score in buckets:
        res = score_account(
            account=acc,
            signals=[
                SignalScoringInput(
                    signal_id=uuid.UUID("00000000-0000-0000-0000-000000000010"),
                    signal_type="funding_event",
                    confidence=1.0,
                    observed_at=BASE_TIME - timedelta(days=age_days),
                )
            ],
            icp_config=icp,
            scoring_config=scoring,
            evaluated_at=BASE_TIME,
        )
        assert res.signal_strength_score == expected_score
        if expected_mult > 0:
            assert (
                res.input_snapshot["signals"][0]["applied_freshness_multiplier"]
                == expected_mult
            )
        else:
            assert res.input_snapshot["excluded_outside_lookback_signal_ids"] == [
                "00000000-0000-0000-0000-000000000010"
            ]


@pytest.mark.parametrize(
    ("age_days", "expected_recency"),
    [
        (0.0, 100.0),
        (7.0, 100.0),
        (7.01, 85.0),
        (14.0, 85.0),
        (14.01, 70.0),
        (30.0, 70.0),
        (30.01, 50.0),
        (60.0, 50.0),
        (60.01, 30.0),
        (90.0, 30.0),
        (90.01, 10.0),
        (250.0, 10.0),
    ],
)
def test_recency_bucket_boundaries(age_days: float, expected_recency: float) -> None:
    res = score_account(
        account=_make_account(),
        signals=[
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000099"),
                signal_type="job_posting",
                confidence=0.8,
                observed_at=BASE_TIME - timedelta(days=age_days),
            )
        ],
        icp_config=ICPProfileConfig(),
        scoring_config=ScoringConfig(),
        evaluated_at=BASE_TIME,
    )
    assert res.recency_score == expected_recency


def test_determinism_max_100_rounding_and_timestamp_sensitivity() -> None:
    icp = ICPProfileConfig()
    scoring = ScoringConfig()
    acc = _make_account()

    # All 8 signal types at confidence=1.0 and fresh -> total score must equal exactly 100.0
    all_signals = [
        SignalScoringInput(
            signal_id=uuid.UUID(f"00000000-0000-0000-0000-00000000000{idx + 1}"),
            signal_type=stype,
            confidence=1.0,
            observed_at=BASE_TIME - timedelta(days=1),
        )
        for idx, stype in enumerate(sorted(ALLOWED_SIGNAL_TYPES))
    ]
    r1 = score_account(
        account=acc,
        signals=all_signals,
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    r2 = score_account(
        account=acc,
        signals=all_signals,
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert r1 == r2
    assert r1.icp_fit_score == 100.0
    assert r1.signal_strength_score == 100.0
    assert r1.recency_score == 100.0
    assert r1.total_score == 100.0
    assert r1.priority_tier == "High"

    # Later evaluation timestamp ages signals and reduces score
    later = score_account(
        account=acc,
        signals=all_signals,
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME + timedelta(days=95),
    )
    assert later.total_score < r1.total_score
    assert later.recency_score == 10.0

    # Rounding & tier threshold checks
    # ICP=100*0.4 + Signal=14.12*0.4 (=5.648) + Recency=100*0.2 (=20) -> 65.648 -> 65.65 Medium
    rounded = score_account(
        account=acc,
        signals=[
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000050"),
                signal_type="job_posting",  # budget 14.0
                confidence=0.875,  # 14 * 0.875 = 12.25
                observed_at=BASE_TIME - timedelta(days=2),
            )
        ],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    # 100*0.4 + 12.25*0.4 + 100*0.2 = 40 + 4.9 + 20 = 64.9
    assert rounded.total_score == 64.9
    assert rounded.priority_tier == "Medium"

    # Tier boundary checks: 75.0 -> High, 74.99 -> Medium, 45.0 -> Medium, 44.99 -> Low
    # Construct deterministic weights (0.0, 1.0, 0.0) so total_score == signal_strength_score
    tier_cfg = ScoringConfig(
        weights={"icp_fit": 0.0, "signal_strength": 1.0, "recency": 0.0},
    )
    # Using job_posting (14) + funding_event (20) + leadership_change (16) + expansion (15) + tech_stack_change (13) = 78
    # Even simpler: vary confidence on budget 100? Let's use weights (0.4, 0.4, 0.2) or (0.0, 1.0, 0.0) with signal_type_weights!
    # With funding_event=20 + leadership_change=16 + expansion=15 + job_posting=14 + tech_stack_change=13 + compliance=10 = 88
    sig_75 = score_account(
        account=_make_account(industry=None, employee_count=None, country=None),
        signals=[
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000060"),
                signal_type="funding_event",
                confidence=0.75,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000061"),
                signal_type="leadership_change",
                confidence=1.0,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000062"),
                signal_type="expansion",
                confidence=1.0,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000063"),
                signal_type="job_posting",
                confidence=1.0,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000064"),
                signal_type="tech_stack_change",
                confidence=1.0,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000065"),
                signal_type="partnership",
                confidence=0.4,  # 20*0.75=15 + 16 + 15 + 14 + 13 + 2 = 75.0
                observed_at=BASE_TIME - timedelta(days=1),
            ),
        ],
        icp_config=icp,
        scoring_config=tier_cfg,
        evaluated_at=BASE_TIME,
    )
    assert sig_75.total_score == 75.0
    assert sig_75.priority_tier == "High"

    sig_45 = score_account(
        account=_make_account(industry=None, employee_count=None, country=None),
        signals=[
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000070"),
                signal_type="funding_event",
                confidence=1.0,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000071"),
                signal_type="leadership_change",
                confidence=1.0,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000072"),
                signal_type="expansion",
                confidence=0.6,  # 20 + 16 + 9 = 45.0
                observed_at=BASE_TIME - timedelta(days=1),
            ),
        ],
        icp_config=icp,
        scoring_config=tier_cfg,
        evaluated_at=BASE_TIME,
    )
    assert sig_45.total_score == 45.0
    assert sig_45.priority_tier == "Medium"

    sig_44 = score_account(
        account=_make_account(industry=None, employee_count=None, country=None),
        signals=[
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000073"),
                signal_type="funding_event",
                confidence=1.0,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000074"),
                signal_type="leadership_change",
                confidence=1.0,
                observed_at=BASE_TIME - timedelta(days=1),
            ),
            SignalScoringInput(
                signal_id=uuid.UUID("00000000-0000-0000-0000-000000000075"),
                signal_type="expansion",
                confidence=0.59,  # 20 + 16 + 8.85 = 44.85
                observed_at=BASE_TIME - timedelta(days=1),
            ),
        ],
        icp_config=icp,
        scoring_config=tier_cfg,
        evaluated_at=BASE_TIME,
    )
    assert sig_44.total_score == 44.85
    assert sig_44.priority_tier == "Low"


def test_scoring_persistence_history_snapshots_and_api(client: TestClient, db_session: Session) -> None:
    acc = client.post(
        "/api/accounts",
        json={
            "company_name": "Acme Cloud Systems",
            "domain": "acme-cloud.example",
            "industry": "B2B SaaS",
            "employee_count": 420,
            "country": "US",
        },
    ).json()
    sig = client.post(
        "/api/signals",
        json={
            "account_id": acc["id"],
            "signal_type": "funding_event",
            "observed_at": (datetime.now(UTC) - timedelta(days=3)).isoformat(),
            "source_url": "https://acme-cloud.example/news/series-b",
            "evidence_excerpt": "Closed Series B to expand enterprise GTM.",
            "confidence": 0.9,
        },
    ).json()

    # Unknown account returns 404
    unknown_id = str(uuid.uuid4())
    assert client.post(f"/api/accounts/{unknown_id}/score").status_code == 404
    assert client.get(f"/api/accounts/{unknown_id}/scores").status_code == 404

    # Score account (1st time)
    score1_resp = client.post(f"/api/accounts/{acc['id']}/score")
    assert score1_resp.status_code == 200
    s1 = score1_resp.json()
    assert s1["is_current"] is True
    assert s1["formula_version"] == "v1"
    assert s1["icp_fit_score"] == 100.0
    assert s1["signal_strength_score"] == 18.0
    assert s1["recency_score"] == 100.0
    assert s1["total_score"] == 67.2
    assert s1["priority_tier"] == "Medium"
    assert s1["input_snapshot"]["account"] == {
        "industry": "B2B SaaS",
        "employee_count": 420,
        "country": "US",
    }
    assert s1["input_snapshot"]["relevant_signal_ids"] == [sig["id"]]
    assert "icp_profile" in s1["config_snapshot"]
    assert "scoring_config" in s1["config_snapshot"]

    # Account detail includes current_score
    detail = client.get(f"/api/accounts/{acc['id']}").json()
    assert detail["current_score"]["id"] == s1["id"]

    # Change ICP settings and account attributes, then rescore -> historical snapshot stays intact!
    assert (
        client.put(
            "/api/settings/icp",
            json={
                "target_industries": ["Healthcare"],
                "min_employees": 1000,
                "max_employees": 5000,
                "target_countries": ["DE"],
            },
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/accounts/{acc['id']}",
            json={"industry": "Retail", "country": "FR"},
        ).status_code
        == 200
    )

    score2_resp = client.post(f"/api/accounts/{acc['id']}/score")
    assert score2_resp.status_code == 200
    s2 = score2_resp.json()
    assert s2["id"] != s1["id"]
    assert s2["is_current"] is True
    assert s2["icp_fit_score"] == 5.0  # Retail=0, 420 < floor(0.5*1000)=500 -> +5, FR=0

    # Score history newest first with pagination
    hist_p1 = client.get(f"/api/accounts/{acc['id']}/scores?page=1&page_size=1").json()
    hist_p2 = client.get(f"/api/accounts/{acc['id']}/scores?page=2&page_size=1").json()
    assert hist_p1["total"] == 2
    assert hist_p1["total_pages"] == 2
    assert hist_p1["items"][0]["id"] == s2["id"]
    assert hist_p1["items"][0]["is_current"] is True
    assert hist_p2["items"][0]["id"] == s1["id"]
    assert hist_p2["items"][0]["is_current"] is False
    # Historical s1 snapshot retains original B2B SaaS / US / 420 inputs and original ICP config
    assert hist_p2["items"][0]["input_snapshot"]["account"]["industry"] == "B2B SaaS"
    assert "b2b saas" in hist_p2["items"][0]["config_snapshot"]["icp_profile"]["target_industries"]

    # Exactly 1 current score in DB and 2 account_scored audit logs
    current_count = db_session.scalar(
        select(func.count(AccountScore.id)).where(
            AccountScore.account_id == uuid.UUID(acc["id"]),
            AccountScore.is_current.is_(True),
        )
    )
    assert current_count == 1

    audit_count = db_session.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.account_id == uuid.UUID(acc["id"]),
            AuditLog.event_type == "account_scored",
        )
    )
    assert audit_count == 2


def test_concurrent_rescoring_maintains_single_current_score(
    pg_engine, client: TestClient, db_session: Session
) -> None:
    acc = client.post(
        "/api/accounts",
        json={"company_name": "Concurrent Co", "domain": "concurrent.example"},
    ).json()
    acc_uuid = uuid.UUID(acc["id"])

    SessionFactory = sessionmaker(
        bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    barrier = threading.Barrier(2)
    errors: list[Exception] = []

    def rescore_worker(idx: int) -> None:
        with SessionFactory() as session:
            try:
                barrier.wait(timeout=5.0)
                score_and_persist_account(session, acc_uuid, actor=f"worker-{idx}")
            except (SQLAlchemyError, threading.BrokenBarrierError) as exc:
                errors.append(exc)

    t1 = threading.Thread(target=rescore_worker, args=(1,))
    t2 = threading.Thread(target=rescore_worker, args=(2,))
    t1.start()
    t2.start()
    t1.join(timeout=10.0)
    t2.join(timeout=10.0)

    assert errors == []
    db_session.expire_all()
    total_scores = db_session.scalar(
        select(func.count(AccountScore.id)).where(AccountScore.account_id == acc_uuid)
    )
    current_scores = db_session.scalar(
        select(func.count(AccountScore.id)).where(
            AccountScore.account_id == acc_uuid,
            AccountScore.is_current.is_(True),
        )
    )
    assert total_scores == 2
    assert current_scores == 1


def test_recency_signal_outside_lookback_preserved_and_snapshot_ordering(
    client: TestClient, db_session: Session
) -> None:
    icp = ICPProfileConfig()
    scoring = ScoringConfig(lookback_days=180)
    acc_in = _make_account()

    stale_newest_id = uuid.UUID("00000000-0000-0000-0000-000000000201")
    stale_older_id = uuid.UUID("00000000-0000-0000-0000-000000000202")
    future_id = uuid.UUID("00000000-0000-0000-0000-000000000203")

    res = score_account(
        account=acc_in,
        signals=[
            SignalScoringInput(
                signal_id=stale_older_id,
                signal_type="partnership",
                confidence=0.9,
                observed_at=BASE_TIME - timedelta(days=250),
            ),
            SignalScoringInput(
                signal_id=stale_newest_id,
                signal_type="funding_event",
                confidence=0.85,
                observed_at=BASE_TIME - timedelta(days=200),
            ),
            SignalScoringInput(
                signal_id=future_id,
                signal_type="job_posting",
                confidence=1.0,
                observed_at=BASE_TIME + timedelta(days=2),
            ),
        ],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )

    assert res.signal_strength_score == 0.0
    assert res.recency_score == 10.0
    assert res.input_snapshot["recency_signal"] == {
        "signal_id": str(stale_newest_id),
        "observed_at": (BASE_TIME - timedelta(days=200)).isoformat(),
        "age_days": 200.0,
    }
    assert res.input_snapshot["relevant_signal_ids"] == [str(stale_newest_id)]
    assert res.input_snapshot["excluded_future_signal_ids"] == [str(future_id)]
    assert res.input_snapshot["excluded_outside_lookback_signal_ids"] == [
        str(stale_newest_id),
        str(stale_older_id),
    ]
    assert res.input_snapshot["signals"] == [
        {
            "signal_id": str(stale_newest_id),
            "signal_type": "funding_event",
            "confidence": 0.85,
            "observed_at": (BASE_TIME - timedelta(days=200)).isoformat(),
            "age_days": 200.0,
            "included_in_signal_strength": False,
            "applied_freshness_multiplier": None,
            "uncapped_contribution": 0.0,
            "contribution_to_signal_strength": 0.0,
        }
    ]

    # Deterministic snapshot ordering when multiple signals share identical timestamps
    same_ts = BASE_TIME - timedelta(days=5)
    sig_b = SignalScoringInput(
        signal_id=uuid.UUID("00000000-0000-0000-0000-00000000030b"),
        signal_type="job_posting",
        confidence=0.8,
        observed_at=same_ts,
    )
    sig_a = SignalScoringInput(
        signal_id=uuid.UUID("00000000-0000-0000-0000-00000000030a"),
        signal_type="expansion",
        confidence=0.9,
        observed_at=same_ts,
    )
    order_1 = score_account(
        account=acc_in,
        signals=[sig_b, sig_a],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    order_2 = score_account(
        account=acc_in,
        signals=[sig_a, sig_b],
        icp_config=icp,
        scoring_config=scoring,
        evaluated_at=BASE_TIME,
    )
    assert order_1.input_snapshot == order_2.input_snapshot
    assert order_1.input_snapshot["relevant_signal_ids"] == [
        str(sig_a.signal_id),
        str(sig_b.signal_id),
    ]
    assert order_1.input_snapshot["recency_signal"]["signal_id"] == str(sig_a.signal_id)
    assert all(s["included_in_signal_strength"] is True for s in order_1.input_snapshot["signals"])

    # API persistence also preserves recency-driving signal outside lookback window
    created_acc = client.post(
        "/api/accounts",
        json={
            "company_name": "Stale Recency Corp",
            "domain": "stale-recency.example",
            "industry": "B2B SaaS",
            "employee_count": 300,
            "country": "US",
        },
    ).json()
    stale_api_sig = client.post(
        "/api/signals",
        json={
            "account_id": created_acc["id"],
            "signal_type": "partnership",
            "observed_at": (datetime.now(UTC) - timedelta(days=210)).isoformat(),
            "source_url": "https://stale-recency.example/news/old-partner",
            "evidence_excerpt": "Old partner announcement outside 180-day lookback.",
            "confidence": 0.75,
        },
    ).json()
    scored_resp = client.post(f"/api/accounts/{created_acc['id']}/score")
    assert scored_resp.status_code == 200
    body = scored_resp.json()
    assert body["signal_strength_score"] == 0.0
    assert body["recency_score"] == 10.0
    assert body["input_snapshot"]["recency_signal"]["signal_id"] == stale_api_sig["id"]
    assert body["input_snapshot"]["relevant_signal_ids"] == [stale_api_sig["id"]]
    assert body["input_snapshot"]["signals"][0]["included_in_signal_strength"] is False
    assert body["input_snapshot"]["signals"][0]["applied_freshness_multiplier"] is None
    assert db_session.get(AccountScore, uuid.UUID(body["id"])) is not None
