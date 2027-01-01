# SignalPilot

**AI-powered GTM Intelligence Platform**

SignalPilot helps sales and GTM teams manage target accounts, track buying signals, identify high-priority accounts, and get AI-assisted recommendations for their next steps.

## Features

- **Account Management:** Add, update, search, and manage company accounts.
- **Signal Tracking:** Store buying signals and import them using CSV files.
- **Account Scoring:** Calculate account scores based on ICP fit, signal strength, and recency.
- **AI Research:** Generate account research using Groq or the Mock provider.
- **GTM Actions:** Get recommended next steps and approve or dismiss them.
- **Account Routing:** Route approved actions to the right team or queue.
- **Analytics:** View account scores, signals, research, and action summaries.
- **Exports:** Download account and activity data as CSV files.

## Architecture

```mermaid
flowchart TD
    A[React Frontend] --> B[FastAPI Backend]
    B --> C[(PostgreSQL Database)]
    B --> D[AI Research Service]
    D --> E[Groq API / Mock AI]
    B --> F[Background Worker]
    F --> C
    B --> C
```

**How it works:**
1. Users manage accounts and buying signals in the frontend.
2. The backend stores the data in PostgreSQL.
3. The scoring service calculates account priorities.
4. The worker processes AI research jobs.
5. AI recommendations are reviewed by a human before routing.

## Tech Stack

| Part | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Migrations | Alembic |
| AI | Groq API, Mock Provider |
| Background Jobs | PostgreSQL-backed worker |
| Deployment | Docker Compose |

## Getting Started

### Requirements

- Docker Desktop
- Git

### 1. Clone the project

```bash
git clone https://github.com/vivz-git/Signal-To-Action-GTM-Engine.git
cd Signal-To-Action-GTM-Engine
```

### 2. Configure environment

Copy `.env.example` and create a local `.env` file.

```bash
cp .env.example .env
```

Add your Groq API key to `.env` to use real AI research.

```env
AI_PROVIDER=groq
GROQ_API_KEY=your_groq_api_key
```

Keep your API key private. Never upload `.env` to GitHub.

### 3. Start the application

```bash
docker compose up -d --build
```

### 4. Open the application

- Frontend: http://localhost:5173
- Backend API: http://localhost:8000
- API documentation: http://localhost:8000/docs

## AI Research

SignalPilot supports two AI providers:

- **Mock:** Used by default for local development and testing.
- **Groq:** Uses the Groq API to generate AI-assisted account research.

AI recommendations are advisory. Account scores are calculated by the backend, and recommendations require human review before routing.

## Running Tests

Backend:

```bash
cd backend
uv run pytest
```

Frontend:

```bash
cd frontend
npm test
npm run build
```

## Current Limitations

- Buying signals are added manually or through CSV imports. Automatic live signal discovery is not yet available.
- Real AI research requires a valid Groq API key.
- The project does not send automated sales emails or perform outbound outreach.
- The current version is designed as a local, single-user MVP.

## Future Improvements

- Automatic buying signal discovery.
- More CRM integrations.
- User authentication and team-based access.
- More AI research capabilities.
- Automated action delivery.

---

**SignalPilot — Turning account signals into smarter GTM actions.**
