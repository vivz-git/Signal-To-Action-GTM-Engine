"""Signal ingestion, SHA-256 deduplication, filtering, and CSV import services."""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy import desc, func, or_, select
from sqlalchemy.orm import Session

from app.models.accounts import Account
from app.models.intelligence import Signal
from app.schemas.common import ImportRowError, PaginatedResponse
from app.schemas.signals import SignalCreate, SignalImportResult, SignalOut
from app.services.audit import record_audit_log
from app.services.csv_utils import format_validation_error, parse_csv_rows
from app.services.domain_norm import normalize_domain


class DuplicateSignalError(ValueError):
    """Raised when ingesting a signal whose dedupe_hash already exists."""


class SignalTargetNotFoundError(LookupError):
    """Raised when a signal references a non-existent account."""


_SIGNAL_REQUIRED_COLS = {
    "domain",
    "signal_type",
    "observed_at",
    "source_url",
    "evidence_excerpt",
    "confidence",
}


def _canonicalize_url_for_hash(source_url: str) -> str:
    parsed = urlsplit(source_url.strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def compute_signal_dedupe_hash(
    *,
    account_id: uuid.UUID,
    signal_type: str,
    observed_at: datetime,
    source_url: str,
    evidence_excerpt: str,
) -> str:
    """Generate deterministic SHA-256 deduplication hash for an observed signal."""
    canonical_observed = observed_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    canonical_url = _canonicalize_url_for_hash(source_url)
    canonical_excerpt = " ".join(evidence_excerpt.split()).lower()
    canonical_type = signal_type.strip().lower()

    material = "|".join(
        [
            str(account_id).lower(),
            canonical_type,
            canonical_observed,
            canonical_url,
            canonical_excerpt,
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _resolve_account_for_signal(db: Session, payload: SignalCreate) -> Account:
    """Locate target Account by account_id and/or domain, rejecting mismatches."""
    account_by_id: Account | None = None
    if payload.account_id is not None:
        account_by_id = db.get(Account, payload.account_id)
        if account_by_id is None:
            raise SignalTargetNotFoundError(f"Account {payload.account_id} not found")

    if payload.domain:
        norm_domain = normalize_domain(payload.domain)
        if account_by_id is not None:
            if account_by_id.normalized_domain != norm_domain:
                raise ValueError(
                    f"account_id {payload.account_id} ({account_by_id.normalized_domain}) "
                    f"does not match domain {norm_domain!r}"
                )
            return account_by_id

        account_by_domain = db.scalar(
            select(Account).where(Account.normalized_domain == norm_domain)
        )
        if account_by_domain is None:
            raise SignalTargetNotFoundError(
                f"Account not found for normalized domain {norm_domain!r}"
            )
        return account_by_domain

    if account_by_id is not None:
        return account_by_id

    raise ValueError("Either account_id or domain must be provided")


def create_signal(
    db: Session,
    payload: SignalCreate,
    *,
    actor: str = "operator",
) -> SignalOut:
    """Ingest a single validated buying signal with SHA-256 deduplication."""
    account = _resolve_account_for_signal(db, payload)
    observed_dt = payload.observed_at
    assert isinstance(observed_dt, datetime)

    dedupe_hash = compute_signal_dedupe_hash(
        account_id=account.id,
        signal_type=payload.signal_type,
        observed_at=observed_dt,
        source_url=payload.source_url,
        evidence_excerpt=payload.evidence_excerpt,
    )
    existing = db.scalar(select(Signal).where(Signal.dedupe_hash == dedupe_hash))
    if existing is not None:
        raise DuplicateSignalError(
            f"Duplicate signal detected (dedupe_hash={dedupe_hash[:12]}...)"
        )

    signal = Signal(
        account_id=account.id,
        signal_type=payload.signal_type,
        observed_at=observed_dt,
        source_url=payload.source_url,
        evidence_excerpt=payload.evidence_excerpt,
        confidence=payload.confidence,
        ingestion_source=payload.ingestion_source.strip() or "manual",
        dedupe_hash=dedupe_hash,
        raw_payload=payload.raw_payload,
    )
    db.add(signal)
    db.flush()

    record_audit_log(
        db,
        actor=actor,
        event_type="signal_created",
        entity_type="signal",
        entity_id=str(signal.id),
        account_id=account.id,
        details={
            "signal_type": signal.signal_type,
            "confidence": signal.confidence,
            "dedupe_hash": dedupe_hash,
        },
    )
    db.commit()
    db.refresh(signal)

    return SignalOut(
        **{
            **SignalOut.model_validate(signal).model_dump(),
            "company_name": account.company_name,
            "normalized_domain": account.normalized_domain,
        }
    )


def list_signals(
    db: Session,
    *,
    search: str | None = None,
    account_id: uuid.UUID | None = None,
    signal_type: str | None = None,
    min_confidence: float | None = None,
    observed_from: datetime | None = None,
    observed_to: datetime | None = None,
    ingestion_source: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> PaginatedResponse[SignalOut]:
    """Return searchable, filterable, paginated signals ordered by observed_at desc."""
    conditions = []
    if account_id is not None:
        conditions.append(Signal.account_id == account_id)
    if signal_type and signal_type.strip():
        conditions.append(Signal.signal_type == signal_type.strip().lower())
    if min_confidence is not None:
        conditions.append(Signal.confidence >= min_confidence)
    if observed_from is not None:
        conditions.append(Signal.observed_at >= observed_from)
    if observed_to is not None:
        conditions.append(Signal.observed_at <= observed_to)
    if ingestion_source and ingestion_source.strip():
        conditions.append(Signal.ingestion_source == ingestion_source.strip())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                Signal.evidence_excerpt.ilike(pattern),
                Signal.source_url.ilike(pattern),
                Account.company_name.ilike(pattern),
                Account.normalized_domain.ilike(pattern),
            )
        )

    count_stmt = (
        select(func.count(Signal.id))
        .select_from(Signal)
        .join(Account, Signal.account_id == Account.id)
        .where(*conditions)
    )
    total = db.scalar(count_stmt) or 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    offset = (page - 1) * page_size

    rows = db.execute(
        select(Signal, Account.company_name, Account.normalized_domain)
        .join(Account, Signal.account_id == Account.id)
        .where(*conditions)
        .order_by(desc(Signal.observed_at), desc(Signal.created_at))
        .offset(offset)
        .limit(page_size)
    ).all()

    items = [
        SignalOut(
            **{
                **SignalOut.model_validate(sig).model_dump(),
                "company_name": company_name,
                "normalized_domain": normalized_domain,
            }
        )
        for sig, company_name, normalized_domain in rows
    ]

    return PaginatedResponse[SignalOut](
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def import_signals_csv(
    db: Session,
    csv_bytes: bytes,
    *,
    actor: str = "operator",
) -> SignalImportResult:
    """Validate and import buying signals from CSV with SHA-256 deduplication."""
    _, parsed_rows = parse_csv_rows(csv_bytes, required_columns=_SIGNAL_REQUIRED_COLS)

    accounts_by_domain: dict[str, Account] = {
        acc.normalized_domain: acc for acc in db.scalars(select(Account)).all()
    }
    existing_hashes: set[str] = set(db.scalars(select(Signal.dedupe_hash)).all())
    seen_hashes_in_file: dict[str, int] = {}

    created_ids: list[uuid.UUID] = []
    skipped_duplicate_count = 0
    errors: list[ImportRowError] = []
    duplicates: list[ImportRowError] = []

    for parsed in parsed_rows:
        row_num = parsed.row_number
        row = parsed.data
        raw_domain = row.get("domain", "")

        try:
            conf_raw = row.get("confidence", "")
            confidence = float(conf_raw)
            payload = SignalCreate(
                domain=raw_domain,
                signal_type=row.get("signal_type", ""),
                observed_at=row.get("observed_at", ""),
                source_url=row.get("source_url", ""),
                evidence_excerpt=row.get("evidence_excerpt", ""),
                confidence=confidence,
                ingestion_source=row.get("ingestion_source") or "csv",
                raw_payload={"csv_row": row_num},
            )
        except ValidationError as exc:
            field, msg = format_validation_error(exc)
            errors.append(
                ImportRowError(
                    row_number=row_num,
                    field=field,
                    identifier=raw_domain or None,
                    error=msg,
                )
            )
            continue
        except ValueError as exc:
            errors.append(
                ImportRowError(
                    row_number=row_num,
                    field="confidence" if "float" in str(exc).lower() else None,
                    identifier=raw_domain or None,
                    error=str(exc),
                )
            )
            continue

        assert payload.domain is not None
        account = accounts_by_domain.get(payload.domain)
        if account is None:
            errors.append(
                ImportRowError(
                    row_number=row_num,
                    field="domain",
                    identifier=payload.domain,
                    error=f"Account not found for normalized domain {payload.domain!r}",
                )
            )
            continue

        observed_dt = payload.observed_at
        assert isinstance(observed_dt, datetime)
        dedupe_hash = compute_signal_dedupe_hash(
            account_id=account.id,
            signal_type=payload.signal_type,
            observed_at=observed_dt,
            source_url=payload.source_url,
            evidence_excerpt=payload.evidence_excerpt,
        )

        if dedupe_hash in seen_hashes_in_file:
            skipped_duplicate_count += 1
            duplicates.append(
                ImportRowError(
                    row_number=row_num,
                    field="dedupe_hash",
                    identifier=payload.domain,
                    error=f"Duplicate signal within CSV (first seen at row {seen_hashes_in_file[dedupe_hash]})",
                )
            )
            continue
        seen_hashes_in_file[dedupe_hash] = row_num

        if dedupe_hash in existing_hashes:
            skipped_duplicate_count += 1
            duplicates.append(
                ImportRowError(
                    row_number=row_num,
                    field="dedupe_hash",
                    identifier=payload.domain,
                    error="Signal already exists in database (skipped)",
                )
            )
            continue

        signal = Signal(
            account_id=account.id,
            signal_type=payload.signal_type,
            observed_at=observed_dt,
            source_url=payload.source_url,
            evidence_excerpt=payload.evidence_excerpt,
            confidence=payload.confidence,
            ingestion_source=payload.ingestion_source,
            dedupe_hash=dedupe_hash,
            raw_payload=payload.raw_payload,
        )
        db.add(signal)
        db.flush()
        existing_hashes.add(dedupe_hash)
        created_ids.append(signal.id)

        record_audit_log(
            db,
            actor=actor,
            event_type="signal_imported",
            entity_type="signal",
            entity_id=str(signal.id),
            account_id=account.id,
            details={
                "signal_type": signal.signal_type,
                "dedupe_hash": dedupe_hash,
                "row_number": row_num,
            },
        )

    record_audit_log(
        db,
        actor=actor,
        event_type="signals_csv_imported",
        entity_type="import_batch",
        entity_id="signals_csv",
        details={
            "total_rows": len(parsed_rows),
            "created_count": len(created_ids),
            "skipped_duplicate_count": skipped_duplicate_count,
            "error_count": len(errors),
        },
    )
    db.commit()

    return SignalImportResult(
        total_rows=len(parsed_rows),
        created_count=len(created_ids),
        skipped_duplicate_count=skipped_duplicate_count,
        error_count=len(errors),
        errors=errors,
        duplicates=duplicates,
        created_signal_ids=created_ids,
    )
