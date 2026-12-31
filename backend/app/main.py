"""SignalPilot FastAPI application entrypoint."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from typing import Annotated

import structlog
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.routes.accounts import router as accounts_router
from app.api.routes.audit_logs import router as audit_logs_router
from app.api.routes.demo import router as demo_router
from app.api.routes.exports import router as exports_router
from app.api.routes.routing_actions import router as routing_actions_router
from app.api.routes.settings import router as settings_router
from app.api.routes.signals import router as signals_router
from app.api.routes.webhook_events import router as webhook_events_router
from app.core.config import get_settings
from app.core.database import get_db
from app.core.logging import configure_logging, get_logger

settings = get_settings()
configure_logging(settings.log_level)
logger = get_logger(__name__)

app = FastAPI(
    title="SignalPilot API",
    version="0.1.0",
    description="AI-powered GTM Intelligence Platform (Local Single-User MVP)",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(accounts_router)
app.include_router(signals_router)
app.include_router(demo_router)
app.include_router(audit_logs_router)
app.include_router(settings_router)
app.include_router(routing_actions_router)
app.include_router(exports_router)
app.include_router(webhook_events_router)


@app.middleware("http")
async def request_context_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Attach correlation request_id to structlog context and response headers."""
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(
        request_id=request_id,
        method=request.method,
        path=request.url.path,
    )
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        logger.info("http_request", status_code=response.status_code)
        return response
    finally:
        structlog.contextvars.clear_contextvars()


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    """Liveness probe."""
    return {
        "status": "ok",
        "service": "signalpilot-backend",
        "env": settings.app_env,
        "ai_provider": settings.ai_provider,
    }


@app.get("/health/db", tags=["health"])
def health_db(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """Readiness probe verifying PostgreSQL connectivity."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.error("database_health_check_failed", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from exc
    return {"status": "ok", "database": "connected"}
