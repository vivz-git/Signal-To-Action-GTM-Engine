"""Deterministic synthetic demo dataset generator (.example domains only)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.accounts import Account, Contact
from app.models.intelligence import Signal
from app.schemas.signals import DemoSeedResult
from app.services.audit import record_audit_log
from app.services.domain_norm import normalize_domain
from app.services.signals import compute_signal_dedupe_hash


@dataclass(frozen=True)
class _DemoContact:
    full_name: str
    email: str
    title: str
    department: str
    seniority: str


@dataclass(frozen=True)
class _DemoSignal:
    signal_type: str
    days_ago: int
    source_url: str
    evidence_excerpt: str
    confidence: float


@dataclass(frozen=True)
class _DemoAccount:
    company_name: str
    domain: str
    industry: str
    employee_count: int
    country: str
    segment: str
    contact: _DemoContact
    signals: tuple[_DemoSignal, ...]


_SYNTHETIC_ACCOUNTS: tuple[_DemoAccount, ...] = (
    _DemoAccount(
        company_name="Acme Cloud Systems",
        domain="acme-cloud.example",
        industry="B2B SaaS",
        employee_count=420,
        country="US",
        segment="Mid-Market",
        contact=_DemoContact(
            full_name="Jordan Vance",
            email="jordan.vance@acme-cloud.example",
            title="VP of Revenue Operations",
            department="RevOps",
            seniority="VP",
        ),
        signals=(
            _DemoSignal(
                signal_type="job_posting",
                days_ago=4,
                source_url="https://acme-cloud.example/careers/revops-platform-lead",
                evidence_excerpt="[Synthetic Demo] Hiring RevOps Systems Lead to unify outbound signal routing and CRM enrichment.",
                confidence=0.92,
            ),
            _DemoSignal(
                signal_type="tech_stack_change",
                days_ago=11,
                source_url="https://acme-cloud.example/engineering/data-warehouse-migration",
                evidence_excerpt="[Synthetic Demo] Engineering blog notes migration of GTM telemetry to centralized PostgreSQL warehouse.",
                confidence=0.84,
            ),
        ),
    ),
    _DemoAccount(
        company_name="Northstar Ops Platform",
        domain="northstar-ops.example",
        industry="FinTech",
        employee_count=850,
        country="US",
        segment="Enterprise",
        contact=_DemoContact(
            full_name="Priya Nair",
            email="priya.nair@northstar-ops.example",
            title="Head of Growth Engineering",
            department="Growth",
            seniority="Director",
        ),
        signals=(
            _DemoSignal(
                signal_type="funding_event",
                days_ago=9,
                source_url="https://northstar-ops.example/news/series-c-expansion",
                evidence_excerpt="[Synthetic Demo] Announced Series C financing with planned expansion of North America enterprise sales team.",
                confidence=0.95,
            ),
            _DemoSignal(
                signal_type="leadership_change",
                days_ago=16,
                source_url="https://northstar-ops.example/team/new-cro-announcement",
                evidence_excerpt="[Synthetic Demo] Appointed new Chief Revenue Officer focused on signal-driven outbound execution.",
                confidence=0.89,
            ),
        ),
    ),
    _DemoAccount(
        company_name="Beacon Ledger Inc",
        domain="beacon-ledger.example",
        industry="FinTech",
        employee_count=290,
        country="UK",
        segment="Mid-Market",
        contact=_DemoContact(
            full_name="Callum Reid",
            email="callum.reid@beacon-ledger.example",
            title="Director of Sales Strategy",
            department="Sales",
            seniority="Director",
        ),
        signals=(
            _DemoSignal(
                signal_type="compliance_initiative",
                days_ago=19,
                source_url="https://beacon-ledger.example/trust/soc2-automation",
                evidence_excerpt="[Synthetic Demo] Published security trust update requiring human-reviewed audit trails for vendor workflows.",
                confidence=0.78,
            ),
        ),
    ),
    _DemoAccount(
        company_name="Cobalt Security Labs",
        domain="cobalt-security.example",
        industry="Cybersecurity",
        employee_count=610,
        country="CA",
        segment="Enterprise",
        contact=_DemoContact(
            full_name="Elena Rostova",
            email="elena.rostova@cobalt-security.example",
            title="VP of Marketing",
            department="Marketing",
            seniority="VP",
        ),
        signals=(
            _DemoSignal(
                signal_type="product_launch",
                days_ago=6,
                source_url="https://cobalt-security.example/blog/cloud-posture-v3",
                evidence_excerpt="[Synthetic Demo] Launched Cloud Posture v3 targeting mid-market DevSecOps teams.",
                confidence=0.86,
            ),
            _DemoSignal(
                signal_type="expansion",
                days_ago=24,
                source_url="https://cobalt-security.example/press/emea-hub",
                evidence_excerpt="[Synthetic Demo] Opening EMEA commercial hub with 25 planned SDR and AE hires.",
                confidence=0.81,
            ),
        ),
    ),
    _DemoAccount(
        company_name="Veridian Logistics Tech",
        domain="veridian-logistics.example",
        industry="Supply Chain",
        employee_count=1400,
        country="DE",
        segment="Enterprise",
        contact=_DemoContact(
            full_name="Lukas Weber",
            email="lukas.weber@veridian-logistics.example",
            title="Commercial Operations Manager",
            department="Operations",
            seniority="Manager",
        ),
        signals=(
            # Intentionally stale signal (>90 days) for recency-decay testing
            _DemoSignal(
                signal_type="partnership",
                days_ago=115,
                source_url="https://veridian-logistics.example/news/erp-connector",
                evidence_excerpt="[Synthetic Demo] Legacy announcement of warehouse ERP connector partnership.",
                confidence=0.62,
            ),
        ),
    ),
    _DemoAccount(
        company_name="Helios Data Works",
        domain="helios-data.example",
        industry="Data Infrastructure",
        employee_count=160,
        country="US",
        segment="SMB",
        contact=_DemoContact(
            full_name="Maya Chen",
            email="maya.chen@helios-data.example",
            title="Co-Founder",
            department="Executive",
            seniority="C-Level",
        ),
        # Intentionally zero signals for missing-evidence review testing
        signals=(),
    ),
)


def seed_demo_data(db: Session, *, actor: str = "operator") -> DemoSeedResult:
    """Idempotently load clearly labelled synthetic .example accounts, contacts, and signals."""
    anchor = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)

    accounts_created = 0
    accounts_existing = 0
    contacts_created = 0
    signals_created = 0
    signals_skipped_duplicate = 0

    for item in _SYNTHETIC_ACCOUNTS:
        norm_domain = normalize_domain(item.domain)
        account = db.scalar(select(Account).where(Account.normalized_domain == norm_domain))
        if account is None:
            account = Account(
                company_name=item.company_name,
                raw_domain=item.domain,
                normalized_domain=norm_domain,
                industry=item.industry,
                employee_count=item.employee_count,
                country=item.country,
                website_url=f"https://{norm_domain}",
                account_status="active",
                metadata_json={"synthetic_demo": True, "segment": item.segment},
            )
            db.add(account)
            db.flush()
            accounts_created += 1
        else:
            accounts_existing += 1

        existing_contact = db.scalar(
            select(Contact).where(
                Contact.account_id == account.id,
                func.lower(Contact.email) == item.contact.email.lower(),
            )
        )
        if existing_contact is None:
            db.add(
                Contact(
                    account_id=account.id,
                    full_name=item.contact.full_name,
                    email=item.contact.email,
                    title=item.contact.title,
                    department=item.contact.department,
                    seniority=item.contact.seniority,
                    is_primary=True,
                )
            )
            contacts_created += 1

        for sig in item.signals:
            observed_at = anchor - timedelta(days=sig.days_ago)
            dedupe_hash = compute_signal_dedupe_hash(
                account_id=account.id,
                signal_type=sig.signal_type,
                observed_at=observed_at,
                source_url=sig.source_url,
                evidence_excerpt=sig.evidence_excerpt,
            )
            existing_sig = db.scalar(select(Signal).where(Signal.dedupe_hash == dedupe_hash))
            if existing_sig is not None:
                signals_skipped_duplicate += 1
                continue

            db.add(
                Signal(
                    account_id=account.id,
                    signal_type=sig.signal_type,
                    observed_at=observed_at,
                    source_url=sig.source_url,
                    evidence_excerpt=sig.evidence_excerpt,
                    confidence=sig.confidence,
                    ingestion_source="synthetic_demo",
                    dedupe_hash=dedupe_hash,
                    raw_payload={"synthetic_demo": True, "label": "Sample GTM Event"},
                )
            )
            signals_created += 1

    record_audit_log(
        db,
        actor=actor,
        event_type="demo_data_seeded",
        entity_type="demo_dataset",
        entity_id="synthetic_example_v1",
        details={
            "accounts_created": accounts_created,
            "accounts_existing": accounts_existing,
            "contacts_created": contacts_created,
            "signals_created": signals_created,
            "signals_skipped_duplicate": signals_skipped_duplicate,
        },
    )
    db.commit()

    return DemoSeedResult(
        accounts_created=accounts_created,
        accounts_existing=accounts_existing,
        contacts_created=contacts_created,
        signals_created=signals_created,
        signals_skipped_duplicate=signals_skipped_duplicate,
    )
