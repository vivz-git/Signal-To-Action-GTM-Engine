"""Account endpoints: list, create, detail, update, and CSV import."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.accounts import (
    AccountCreate,
    AccountDetailOut,
    AccountImportResult,
    AccountListItemOut,
    AccountOut,
    AccountUpdate,
)
from app.schemas.common import PaginatedResponse
from app.schemas.research import ResearchJobOut, ResearchReportOut
from app.schemas.routing import RoutingActionGenerateRequest, RoutingActionMaterializeResult
from app.schemas.scoring import AccountScoreOut
from app.services.account_scoring import list_account_scores, score_and_persist_account
from app.services.accounts import (
    AccountNotFoundError,
    DuplicateAccountError,
    create_account,
    get_account_detail,
    import_accounts_csv,
    list_accounts,
    update_account,
)
from app.services.csv_utils import CSVFormatError, read_bounded_upload
from app.services.research import list_account_reports
from app.services.research_jobs import (
    IdempotencyConflictError,
    InvalidIdempotencyKeyError,
    WorkflowJobNotFoundError,
    enqueue_account_research_job,
    get_account_research_job,
)
from app.services.routing_actions import (
    ResearchReportNotCompletedError,
    ResearchReportNotFoundError,
    materialize_actions_from_report,
)

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


@router.get("", response_model=PaginatedResponse[AccountListItemOut])
def list_accounts_endpoint(
    db: Annotated[Session, Depends(get_db)],
    search: str | None = Query(default=None, max_length=200),
    industry: str | None = Query(default=None, max_length=120),
    country: str | None = Query(default=None, max_length=100),
    account_status: str | None = Query(default=None, max_length=50),
    min_employees: int | None = Query(default=None, ge=1),
    max_employees: int | None = Query(default=None, ge=1),
    sort_by: Literal["created_at", "company_name", "employee_count"] = "created_at",
    sort_order: Literal["asc", "desc"] = "desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedResponse[AccountListItemOut]:
    """List accounts with search, filtering, sorting, and pagination."""
    return list_accounts(
        db,
        search=search,
        industry=industry,
        country=country,
        account_status=account_status,
        min_employees=min_employees,
        max_employees=max_employees,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_account_endpoint(
    payload: AccountCreate,
    db: Annotated[Session, Depends(get_db)],
) -> AccountOut:
    """Create a single account with domain normalization and deduplication."""
    try:
        account = create_account(db, payload)
    except DuplicateAccountError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return AccountOut.model_validate(account)


@router.post("/import", response_model=AccountImportResult)
async def import_accounts_csv_endpoint(
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
    duplicate_strategy: Literal["skip", "update"] = Query(default="skip"),
) -> AccountImportResult:
    """Upload a target-account CSV with row validation and deduplication."""
    try:
        csv_bytes = await read_bounded_upload(file)
        return import_accounts_csv(db, csv_bytes, duplicate_strategy=duplicate_strategy)
    except CSVFormatError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/{account_id}", response_model=AccountDetailOut)
def get_account_detail_endpoint(
    account_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> AccountDetailOut:
    """Return full detail for a single account including contacts and signals."""
    try:
        return get_account_detail(db, account_id)
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.patch("/{account_id}", response_model=AccountOut)
def update_account_endpoint(
    account_id: uuid.UUID,
    payload: AccountUpdate,
    db: Annotated[Session, Depends(get_db)],
) -> AccountOut:
    """Update account metadata or status."""
    try:
        account = update_account(db, account_id, payload)
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return AccountOut.model_validate(account)


@router.post("/{account_id}/score", response_model=AccountScoreOut)
def score_account_endpoint(
    account_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> AccountScoreOut:
    """Run deterministic scoring for an account and persist the new current score."""
    try:
        return score_and_persist_account(db, account_id)
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/{account_id}/scores", response_model=PaginatedResponse[AccountScoreOut])
def list_account_scores_endpoint(
    account_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedResponse[AccountScoreOut]:
    """Return score history for an account, newest first."""
    try:
        return list_account_scores(db, account_id, page=page, page_size=page_size)
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/{account_id}/research",
    response_model=ResearchJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def enqueue_account_research_endpoint(
    account_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ResearchJobOut:
    """Enqueue an asynchronous PostgreSQL-backed WorkflowRun for account research."""
    try:
        return enqueue_account_research_job(db, account_id, idempotency_key=idempotency_key)
    except InvalidIdempotencyKeyError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/{account_id}/research/jobs/{job_id}", response_model=ResearchJobOut)
def get_account_research_job_endpoint(
    account_id: uuid.UUID,
    job_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> ResearchJobOut:
    """Return account-scoped status and result summary for a background research job."""
    try:
        return get_account_research_job(db, account_id, job_id)
    except (AccountNotFoundError, WorkflowJobNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.get("/{account_id}/reports", response_model=PaginatedResponse[ResearchReportOut])
def list_account_reports_endpoint(
    account_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedResponse[ResearchReportOut]:
    """Return saved AI research reports for an account, newest first."""
    try:
        return list_account_reports(db, account_id, page=page, page_size=page_size)
    except AccountNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/{account_id}/routing-actions/from-report",
    response_model=RoutingActionMaterializeResult,
)
def materialize_account_routing_actions_endpoint(
    account_id: uuid.UUID,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    payload: RoutingActionGenerateRequest | None = None,
) -> RoutingActionMaterializeResult:
    """Idempotently materialize suggested_next_actions from a completed ResearchReport."""
    report_id = payload.research_report_id if payload is not None else None
    try:
        result = materialize_actions_from_report(
            db, account_id, research_report_id=report_id
        )
    except (AccountNotFoundError, ResearchReportNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ResearchReportNotCompletedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    response.status_code = (
        status.HTTP_201_CREATED if result.created_count > 0 else status.HTTP_200_OK
    )
    return result
