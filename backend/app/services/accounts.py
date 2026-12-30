"""Account CRUD, filtering, pagination, and CSV import services."""

from __future__ import annotations

import json
import uuid
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import asc, desc, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.accounts import Account, Contact
from app.models.intelligence import AccountScore, ResearchReport, Signal
from app.schemas.accounts import (
    AccountCreate,
    AccountDetailOut,
    AccountImportResult,
    AccountListItemOut,
    AccountOut,
    AccountUpdate,
    ContactInput,
    ContactOut,
)
from app.schemas.common import ImportRowError, PaginatedResponse
from app.schemas.research import ResearchReportOut
from app.schemas.scoring import AccountScoreOut
from app.schemas.signals import SignalOut
from app.services.audit import record_audit_log
from app.services.csv_utils import format_validation_error, parse_csv_rows
from app.services.domain_norm import normalize_domain


class DuplicateAccountError(ValueError):
    """Raised when creating an account whose normalized domain already exists."""


class AccountNotFoundError(LookupError):
    """Raised when an account ID cannot be found."""


_ACCOUNT_REQUIRED_COLS = {"company_name", "domain"}
_ACCOUNT_KNOWN_COLS = {
    "company_name",
    "domain",
    "industry",
    "employee_count",
    "country",
    "website_url",
    "account_status",
    "metadata_json",
    "contact_name",
    "contact_email",
    "contact_title",
    "contact_department",
    "contact_seniority",
}


def _normalize_contact_name(full_name: str) -> str:
    """Normalize contact full name for deterministic case/whitespace-insensitive matching."""
    return " ".join(full_name.split()).lower()


def _find_existing_contact(
    db: Session,
    account_id: uuid.UUID,
    contact_data: ContactInput,
) -> Contact | None:
    """Locate an existing contact by email, or deterministically by normalized name without email."""
    if contact_data.email:
        return db.scalar(
            select(Contact).where(
                Contact.account_id == account_id,
                func.lower(Contact.email) == contact_data.email.lower(),
            )
        )

    norm_name = _normalize_contact_name(contact_data.full_name)
    candidates = db.scalars(
        select(Contact)
        .where(Contact.account_id == account_id)
        .order_by(desc(Contact.is_primary), asc(Contact.created_at), asc(Contact.id))
    ).all()
    name_matches = [c for c in candidates if _normalize_contact_name(c.full_name) == norm_name]
    if not name_matches:
        return None

    # Prefer contacts that also have no email; if multiple exist, pick deterministically
    # (primary/title match/oldest) so repeated email-less imports never multiply records.
    emailless_matches = [c for c in name_matches if c.email is None]
    if emailless_matches:
        if contact_data.title:
            norm_title = contact_data.title.strip().lower()
            for match in emailless_matches:
                if match.title and match.title.strip().lower() == norm_title:
                    return match
        return emailless_matches[0]

    # Only reuse an email-bearing contact when the name is unambiguous for this account.
    if len(name_matches) == 1:
        return name_matches[0]

    return None


def _upsert_primary_contact(
    db: Session,
    account: Account,
    contact_data: ContactInput,
) -> Contact:
    """Create or update a contact, demoting other primary contacts when set as primary."""
    existing = _find_existing_contact(db, account.id, contact_data)

    if contact_data.is_primary:
        demote_stmt = update(Contact).where(
            Contact.account_id == account.id,
            Contact.is_primary.is_(True),
        )
        if existing is not None:
            demote_stmt = demote_stmt.where(Contact.id != existing.id)
        db.execute(demote_stmt.values(is_primary=False))

    if existing is not None:
        existing.full_name = " ".join(contact_data.full_name.split())
        if contact_data.email:
            existing.email = contact_data.email
        existing.title = contact_data.title or existing.title
        existing.department = contact_data.department or existing.department
        existing.seniority = contact_data.seniority or existing.seniority
        existing.is_primary = contact_data.is_primary
        db.flush()
        return existing

    contact = Contact(
        account_id=account.id,
        full_name=" ".join(contact_data.full_name.split()),
        email=contact_data.email,
        title=contact_data.title,
        department=contact_data.department,
        seniority=contact_data.seniority,
        is_primary=contact_data.is_primary,
    )
    db.add(contact)
    db.flush()
    return contact


def create_account(
    db: Session,
    payload: AccountCreate,
    *,
    actor: str = "operator",
) -> Account:
    """Create a single account with normalized domain deduplication and audit logging."""
    norm_domain = normalize_domain(payload.domain)
    existing = db.scalar(select(Account).where(Account.normalized_domain == norm_domain))
    if existing is not None:
        raise DuplicateAccountError(f"Account already exists for domain {norm_domain!r}")

    account = Account(
        company_name=payload.company_name,
        raw_domain=payload.domain.strip(),
        normalized_domain=norm_domain,
        industry=payload.industry.strip() if payload.industry else None,
        employee_count=payload.employee_count,
        country=payload.country.strip() if payload.country else None,
        website_url=payload.website_url or f"https://{norm_domain}",
        account_status=payload.account_status.strip() or "active",
        metadata_json=payload.metadata_json,
    )
    db.add(account)
    db.flush()

    if payload.primary_contact is not None:
        _upsert_primary_contact(db, account, payload.primary_contact)

    record_audit_log(
        db,
        actor=actor,
        event_type="account_created",
        entity_type="account",
        entity_id=str(account.id),
        account_id=account.id,
        details={"normalized_domain": norm_domain, "company_name": account.company_name},
    )
    db.commit()
    db.refresh(account)
    return account


def update_account(
    db: Session,
    account_id: uuid.UUID,
    payload: AccountUpdate,
    *,
    actor: str = "operator",
) -> Account:
    """Update mutable metadata on an existing account and record an audit log."""
    account = db.get(Account, account_id)
    if account is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    changes: dict[str, Any] = {}
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        if getattr(account, field) != value:
            setattr(account, field, value)
            changes[field] = value

    if changes:
        record_audit_log(
            db,
            actor=actor,
            event_type="account_updated",
            entity_type="account",
            entity_id=str(account.id),
            account_id=account.id,
            details={"updated_fields": sorted(changes.keys())},
        )
        db.commit()
        db.refresh(account)

    return account


def list_accounts(
    db: Session,
    *,
    search: str | None = None,
    industry: str | None = None,
    country: str | None = None,
    account_status: str | None = None,
    min_employees: int | None = None,
    max_employees: int | None = None,
    sort_by: Literal["created_at", "company_name", "employee_count"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
    page: int = 1,
    page_size: int = 20,
) -> PaginatedResponse[AccountListItemOut]:
    """Return searchable, filterable, paginated accounts with contact and signal counts."""
    conditions = []
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                Account.company_name.ilike(pattern),
                Account.normalized_domain.ilike(pattern),
                Account.industry.ilike(pattern),
            )
        )
    if industry and industry.strip():
        conditions.append(Account.industry.ilike(industry.strip()))
    if country and country.strip():
        conditions.append(Account.country.ilike(country.strip()))
    if account_status and account_status.strip():
        conditions.append(Account.account_status == account_status.strip())
    if min_employees is not None:
        conditions.append(Account.employee_count >= min_employees)
    if max_employees is not None:
        conditions.append(Account.employee_count <= max_employees)

    total = db.scalar(select(func.count(Account.id)).where(*conditions)) or 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    offset = (page - 1) * page_size

    sort_column_map = {
        "created_at": Account.created_at,
        "company_name": Account.company_name,
        "employee_count": Account.employee_count,
    }
    sort_col = sort_column_map[sort_by]
    order_clause = asc(sort_col) if sort_order == "asc" else desc(sort_col)

    signal_counts_sub = (
        select(Signal.account_id, func.count(Signal.id).label("signal_count"))
        .group_by(Signal.account_id)
        .subquery()
    )
    contact_counts_sub = (
        select(Contact.account_id, func.count(Contact.id).label("contact_count"))
        .group_by(Contact.account_id)
        .subquery()
    )

    stmt = (
        select(
            Account,
            func.coalesce(signal_counts_sub.c.signal_count, 0).label("signal_count"),
            func.coalesce(contact_counts_sub.c.contact_count, 0).label("contact_count"),
        )
        .outerjoin(signal_counts_sub, Account.id == signal_counts_sub.c.account_id)
        .outerjoin(contact_counts_sub, Account.id == contact_counts_sub.c.account_id)
        .where(*conditions)
        .order_by(order_clause, desc(Account.id))
        .offset(offset)
        .limit(page_size)
    )

    rows = db.execute(stmt).all()
    items = []
    for account, sig_cnt, cnt_cnt in rows:
        base = AccountOut.model_validate(account).model_dump()
        items.append(
            AccountListItemOut(
                **base,
                signal_count=int(sig_cnt or 0),
                contact_count=int(cnt_cnt or 0),
            )
        )

    return PaginatedResponse[AccountListItemOut](
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_account_detail(db: Session, account_id: uuid.UUID) -> AccountDetailOut:
    """Return full account detail with contacts and recent signals."""
    account = db.get(Account, account_id)
    if account is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    contacts = db.scalars(
        select(Contact)
        .where(Contact.account_id == account_id)
        .order_by(desc(Contact.is_primary), asc(Contact.full_name))
    ).all()
    signals = db.scalars(
        select(Signal)
        .where(Signal.account_id == account_id)
        .order_by(desc(Signal.observed_at), desc(Signal.created_at))
        .limit(50)
    ).all()
    signal_count = (
        db.scalar(select(func.count(Signal.id)).where(Signal.account_id == account_id)) or 0
    )
    current_score = db.scalar(
        select(AccountScore).where(
            AccountScore.account_id == account_id,
            AccountScore.is_current.is_(True),
        )
    )
    latest_report = db.scalar(
        select(ResearchReport)
        .where(
            ResearchReport.account_id == account_id,
            ResearchReport.status == "completed",
        )
        .order_by(desc(ResearchReport.created_at), desc(ResearchReport.id))
        .limit(1)
    )

    base = AccountOut.model_validate(account).model_dump()
    return AccountDetailOut(
        **base,
        contacts=[ContactOut.model_validate(c) for c in contacts],
        recent_signals=[
            SignalOut(
                **{
                    **SignalOut.model_validate(s).model_dump(),
                    "company_name": account.company_name,
                    "normalized_domain": account.normalized_domain,
                }
            )
            for s in signals
        ],
        signal_count=int(signal_count),
        current_score=(
            AccountScoreOut.model_validate(current_score) if current_score is not None else None
        ),
        latest_report=(
            ResearchReportOut.model_validate(latest_report) if latest_report is not None else None
        ),
    )


def _parse_metadata_from_row(row: dict[str, str]) -> dict[str, Any]:
    """Parse optional metadata_json column plus any extra metadata CSV columns."""
    metadata: dict[str, Any] = {}
    raw_meta = row.get("metadata_json", "").strip()
    if raw_meta:
        try:
            parsed = json.loads(raw_meta)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in metadata_json: {exc.msg}") from exc
        if not isinstance(parsed, dict):
            raise ValueError("metadata_json must be a JSON object")
        metadata.update(parsed)

    for key, val in row.items():
        if key not in _ACCOUNT_KNOWN_COLS and val:
            metadata[key] = val

    return metadata


def _parse_contact_from_row(row: dict[str, str]) -> ContactInput | None:
    """Build optional ContactInput from CSV contact columns."""
    name = row.get("contact_name", "").strip()
    email = row.get("contact_email", "").strip()
    title = row.get("contact_title", "").strip()
    department = row.get("contact_department", "").strip()
    seniority = row.get("contact_seniority", "").strip()

    if not any([name, email, title, department, seniority]):
        return None
    if not name:
        raise ValueError("contact_name is required when contact fields are supplied")

    return ContactInput(
        full_name=name,
        email=email or None,
        title=title or None,
        department=department or None,
        seniority=seniority or None,
        is_primary=True,
    )


def import_accounts_csv(
    db: Session,
    csv_bytes: bytes,
    *,
    duplicate_strategy: Literal["skip", "update"] = "skip",
    actor: str = "operator",
) -> AccountImportResult:
    """Validate and import accounts from CSV with intra-file & DB deduplication."""
    _, parsed_rows = parse_csv_rows(csv_bytes, required_columns=_ACCOUNT_REQUIRED_COLS)

    seen_in_file: dict[str, int] = {}
    existing_by_domain: dict[str, Account] = {
        acc.normalized_domain: acc for acc in db.scalars(select(Account)).all()
    }

    created_ids: list[uuid.UUID] = []
    updated_count = 0
    skipped_duplicate_count = 0
    errors: list[ImportRowError] = []
    duplicates: list[ImportRowError] = []

    for parsed in parsed_rows:
        row_num = parsed.row_number
        row = parsed.data
        raw_domain = row.get("domain", "")

        try:
            metadata = _parse_metadata_from_row(row)
            primary_contact = _parse_contact_from_row(row)
            emp_raw = row.get("employee_count", "").strip()
            emp_count = int(emp_raw) if emp_raw else None

            payload = AccountCreate(
                company_name=row.get("company_name", ""),
                domain=raw_domain,
                industry=row.get("industry") or None,
                employee_count=emp_count,
                country=row.get("country") or None,
                website_url=row.get("website_url") or None,
                account_status=row.get("account_status") or "active",
                metadata_json=metadata,
                primary_contact=primary_contact,
            )
            norm_domain = normalize_domain(payload.domain)
        except ValidationError as exc:
            field, msg = format_validation_error(exc)
            errors.append(
                ImportRowError(
                    row_number=row_num,
                    field=field,
                    identifier=raw_domain or row.get("company_name") or None,
                    error=msg,
                )
            )
            continue
        except ValueError as exc:
            errors.append(
                ImportRowError(
                    row_number=row_num,
                    field="domain" if "domain" in str(exc).lower() else None,
                    identifier=raw_domain or row.get("company_name") or None,
                    error=str(exc),
                )
            )
            continue

        # 1. Intra-file deduplication
        if norm_domain in seen_in_file:
            skipped_duplicate_count += 1
            duplicates.append(
                ImportRowError(
                    row_number=row_num,
                    field="domain",
                    identifier=norm_domain,
                    error=f"Duplicate domain within uploaded CSV (first seen at row {seen_in_file[norm_domain]})",
                )
            )
            continue
        seen_in_file[norm_domain] = row_num

        # 2. Database deduplication
        existing = existing_by_domain.get(norm_domain)
        if existing is not None:
            if duplicate_strategy == "skip":
                skipped_duplicate_count += 1
                duplicates.append(
                    ImportRowError(
                        row_number=row_num,
                        field="domain",
                        identifier=norm_domain,
                        error="Account already exists in database (skipped)",
                    )
                )
                continue

            existing.company_name = payload.company_name
            if payload.industry is not None:
                existing.industry = payload.industry.strip() or None
            if payload.employee_count is not None:
                existing.employee_count = payload.employee_count
            if payload.country is not None:
                existing.country = payload.country.strip() or None
            if payload.website_url is not None:
                existing.website_url = payload.website_url
            if payload.metadata_json:
                existing.metadata_json = {**existing.metadata_json, **payload.metadata_json}
            if payload.primary_contact is not None:
                _upsert_primary_contact(db, existing, payload.primary_contact)
            updated_count += 1
            record_audit_log(
                db,
                actor=actor,
                event_type="account_updated_via_import",
                entity_type="account",
                entity_id=str(existing.id),
                account_id=existing.id,
                details={"normalized_domain": norm_domain, "row_number": row_num},
            )
            continue

        # 3. Create new account
        account = Account(
            company_name=payload.company_name,
            raw_domain=payload.domain,
            normalized_domain=norm_domain,
            industry=payload.industry.strip() if payload.industry else None,
            employee_count=payload.employee_count,
            country=payload.country.strip() if payload.country else None,
            website_url=payload.website_url or f"https://{norm_domain}",
            account_status=payload.account_status.strip() or "active",
            metadata_json=payload.metadata_json,
        )
        db.add(account)
        db.flush()
        if payload.primary_contact is not None:
            _upsert_primary_contact(db, account, payload.primary_contact)
        existing_by_domain[norm_domain] = account
        created_ids.append(account.id)
        record_audit_log(
            db,
            actor=actor,
            event_type="account_imported",
            entity_type="account",
            entity_id=str(account.id),
            account_id=account.id,
            details={"normalized_domain": norm_domain, "row_number": row_num},
        )

    record_audit_log(
        db,
        actor=actor,
        event_type="accounts_csv_imported",
        entity_type="import_batch",
        entity_id="accounts_csv",
        details={
            "total_rows": len(parsed_rows),
            "created_count": len(created_ids),
            "updated_count": updated_count,
            "skipped_duplicate_count": skipped_duplicate_count,
            "error_count": len(errors),
            "duplicate_strategy": duplicate_strategy,
        },
    )
    db.commit()

    return AccountImportResult(
        total_rows=len(parsed_rows),
        created_count=len(created_ids),
        updated_count=updated_count,
        skipped_duplicate_count=skipped_duplicate_count,
        error_count=len(errors),
        errors=errors,
        duplicates=duplicates,
        created_account_ids=created_ids,
    )
