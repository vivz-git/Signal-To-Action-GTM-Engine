# SignalPilot

AI-powered B2B SaaS GTM Intelligence Platform: target-account CSV ingestion, buying signal tracking, grounded AI evidence analysis, deterministic explainable scoring, and human-in-the-loop routing.

> **Security & Deployment Posture (MVP)**
> SignalPilot MVP is configured for **local, single-user development** (`127.0.0.1` service bindings). Do **not** expose this application to a public network without adding authentication and role-based authorization on API routes. Outbound webhook dispatch is disabled by default (`WEBHOOK_ENABLED=false`) and operates only on human-approved actions.

## Tech Stack
- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, `structlog`
- **Background Worker**: PostgreSQL-backed `WorkflowRun` worker (`FOR UPDATE SKIP LOCKED`, `lease_token` fencing, heartbeat & stale-job recovery)
- **Database**: PostgreSQL 16
- **Frontend**: React 19, TypeScript, Vite, Tailwind CSS, TanStack Query
- **AI Abstraction**: `AI_PROVIDER=mock` (default, deterministic, no paid keys), `gemini` (`GEMINI_MODEL=gemini-3.8-flash`), or `openai` (`OPENAI_MODEL=gpt-4o-mini`)

## Local Windows Setup (Python 3.12)

If your global `python` command points to an older Python (e.g., 3.10), **do not use bare `python`**. Use `uv` or an explicit Python 3.12 executable (`backend/pyproject.toml` requires Python `>=3.12,<3.14`):

```powershell
# 1. Copy environment file
Copy-Item .env.example .env

# 2. Backend virtual environment using Python 3.12 via uv
cd backend
uv venv --python 3.12
uv sync --python 3.12 --frozen
.venv\Scripts\Activate.ps1

# Alternative without uv (using explicit Python 3.12 path):
# C:\Users\HP\.local\bin\python3.12.exe -m venv .venv
```

## Docker Compose Setup

```powershell
docker compose up -d --build
```

Services (bound to `127.0.0.1` only):
- PostgreSQL: `127.0.0.1:5432`
- Backend API: `http://127.0.0.1:8000` (`/health`, `/health/db`)
- Worker: background `python -m app.worker`
- Frontend: `http://127.0.0.1:5173`

## Running Migrations & Tests

```powershell
cd backend
uv run alembic upgrade head
uv run pytest
```

Frontend build & tests:

```powershell
cd frontend
npm ci
npm run build
npm test
```
