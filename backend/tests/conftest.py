"""Pytest fixtures for Milestone 1 PostgreSQL schema and API verification."""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic.config import Config
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from alembic import command

load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)

from app.core.database import Base, get_db
from app.main import app

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://signalpilot:signalpilot_dev_password@localhost:5432/signalpilot_test",
)


@pytest.fixture(scope="session")
def pg_engine():
    """Verify PostgreSQL test DB connectivity, apply Alembic migrations, and return engine."""
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True, future=True)
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))

    alembic_ini = Path(__file__).resolve().parents[1] / "alembic.ini"
    alembic_cfg = Config(str(alembic_ini))
    alembic_cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)

    # Reset public schema cleanly so migrations are verified from scratch on each test run.
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))

    command.upgrade(alembic_cfg, "head")
    yield engine
    engine.dispose()


@pytest.fixture()
def db_session(pg_engine) -> Generator[Session, None, None]:
    """Provide an isolated database session and truncate tables after each test."""
    SessionTesting = sessionmaker(
        bind=pg_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    session = SessionTesting()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        table_names = ", ".join(
            f'"{table.name}"' for table in reversed(Base.metadata.sorted_tables)
        )
        if table_names:
            with pg_engine.begin() as conn:
                conn.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to the test PostgreSQL session."""

    def _override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
