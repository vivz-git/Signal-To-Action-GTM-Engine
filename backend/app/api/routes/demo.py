"""Synthetic demo data endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.signals import DemoSeedResult
from app.services.demo_seed import seed_demo_data

router = APIRouter(prefix="/api/demo", tags=["demo"])


@router.post("/seed", response_model=DemoSeedResult)
def seed_demo_endpoint(db: Annotated[Session, Depends(get_db)]) -> DemoSeedResult:
    """Idempotently load synthetic .example demo accounts, contacts, and signals."""
    return seed_demo_data(db)
