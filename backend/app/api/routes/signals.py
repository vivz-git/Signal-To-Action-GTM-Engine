"""Signal endpoints: list, create, and CSV import."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.common import PaginatedResponse
from app.schemas.signals import SignalCreate, SignalImportResult, SignalOut
from app.services.csv_utils import CSVFormatError, read_bounded_upload
from app.services.signals import (
    DuplicateSignalError,
    SignalTargetNotFoundError,
    create_signal,
    import_signals_csv,
    list_signals,
)

router = APIRouter(prefix="/api/signals", tags=["signals"])


@router.get("", response_model=PaginatedResponse[SignalOut])
def list_signals_endpoint(
    db: Annotated[Session, Depends(get_db)],
    search: str | None = Query(default=None, max_length=200),
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    signal_type: str | None = Query(default=None, max_length=100),
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    observed_from: Annotated[datetime | None, Query()] = None,
    observed_to: Annotated[datetime | None, Query()] = None,
    ingestion_source: str | None = Query(default=None, max_length=100),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> PaginatedResponse[SignalOut]:
    """List buying signals with search, filters, and pagination."""
    return list_signals(
        db,
        search=search,
        account_id=account_id,
        signal_type=signal_type,
        min_confidence=min_confidence,
        observed_from=observed_from,
        observed_to=observed_to,
        ingestion_source=ingestion_source,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=SignalOut, status_code=status.HTTP_201_CREATED)
def create_signal_endpoint(
    payload: SignalCreate,
    db: Annotated[Session, Depends(get_db)],
) -> SignalOut:
    """Ingest a single validated buying signal."""
    try:
        return create_signal(db, payload)
    except SignalTargetNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DuplicateSignalError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/import", response_model=SignalImportResult)
async def import_signals_csv_endpoint(
    db: Annotated[Session, Depends(get_db)],
    file: Annotated[UploadFile, File(...)],
) -> SignalImportResult:
    """Upload a signals CSV with domain resolution and SHA-256 deduplication."""
    try:
        csv_bytes = await read_bounded_upload(file)
        return import_signals_csv(db, csv_bytes)
    except CSVFormatError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
