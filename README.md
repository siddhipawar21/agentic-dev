# Multi-Agent AI System with Persistent Memory and Evaluation Harness

Platform for automated software development: a user request is processed by FastAPI, orchestrated by LangGraph across Planner, Coder, Tester, and Reviewer agents, evaluated by a real harness, and grounded in dual-layer memory (SQLite episodic + ChromaDB semantic).

This is an academic implementation aligned with the project synopsis/SRS. DEMO MODE is clearly labeled. Simulated LLM output is never presented as experimental results.

## Architecture

```
USER REQUEST
    → FastAPI
    → LangGraph orchestrator
    → retrieve_memory
    → Planner → Coder → Tester → Reviewer
    → Evaluation harness
    → PASS → start isolated runtime → live preview
    → FAIL → feedback → targeted re-execution (max iterations)
```

Memory (shared interface, not per-agent ad hoc queries):

- SQLite: sessions, agent events, workflow runs, evaluation results
- ChromaDB: requirements, decisions, failures, solutions, review notes

After a **PASS**, the platform starts the generated FastAPI app on a loopback port and reverse-proxies it into the right-hand Live Preview. ZIP download remains available as a secondary action.

## Two visual environments

- **Landing (`/`)** — authored ThreeUI Complete Shelf (`complete-shelf-v2.html`, Three.js r165). This 3D scene is mounted only on the home route and is unmounted when you leave.
- **Application** — Dashboard, Projects, Agents, Memory, Evaluations, Runs, Docs, Settings, Command Center, and Login share a minimal dark `AppBackground`. The bookshelf is not a global wallpaper.

Start development on the landing page enters Command Center (`/command-center` → current run or `/projects/new`). Desktop command center: agents | files/workflow/terminal | live preview. Ctrl/Cmd+K opens the command palette. Themes: dark, light, system. Sign in at `/login` with email/password (local demo account when seeded) or Google OAuth when configured. Workspace routes require a session.

Canonical Complete Shelf SHA-256: `606f200fed8602c243f40a11c8c364f0e625c57f80e7c97dc76419da207f198e` (stored as `frontend/public/landing-pages/complete-shelf-v2.canonical.html`). The served HTML remaps volume copy to Planner / Coder / Tester / Reviewer / Evaluation / Memory / Preview and adds a `postMessage` bridge for real workflow selection.

## Technology stack

Backend: Python, FastAPI, LangGraph, LangChain, OpenAI API (optional), SQLite, ChromaDB, GitHub API (optional), Docker, Git

Frontend: Next.js, React, TypeScript, Tailwind CSS, ThreeUI Complete Shelf (Three.js r165), Lucide, Recharts

## Prerequisites

- Python 3.12+
- Node.js 20+
- Git
- Optional: Docker, OpenAI API key, GitHub token

## Installation

```bash
git clone <this-repo>
cd <repo>
cp .env.example .env
```

## Environment variables

See `.env.example`. Never put secrets in frontend source.

| Variable | Purpose |
| --- | --- |
| `LLM_PROVIDER` | `openrouter`, `openai`, or `gemini` |
| `OPENROUTER_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` | Server-side provider key. Never put this in frontend code. |
| `MODEL_NAME` | Default `gpt-4o-mini` |
| `DATABASE_URL` | SQLite URL |
| `CHROMA_PATH` | Chroma persistence directory |
| `GITHUB_TOKEN` | Optional GitHub automation |
| `CORS_ORIGINS` | Allowed frontend origins |

If the selected provider has no API key, the API still starts and reports that the provider is not configured. Workflows stop instead of inventing a plan or source files.

## Backend setup

```bash
cd backend
python -m pip install -r requirements.txt
cd ..
PYTHONPATH=backend python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 18765
```

SQLite and Chroma directories are created on startup (`data/sqlite`, `data/chroma`).

OpenAPI: http://127.0.0.1:18765/docs

Health: http://127.0.0.1:18765/health

## Frontend setup

```bash
cd frontend
npm install
# optional: export NEXT_PUBLIC_API_URL=http://127.0.0.1:18765
npm run dev
```

UI: http://127.0.0.1:43123

## Database setup

No manual migration is required. `init_db()` creates:

- `projects`, `sessions`, `workflow_runs`, `agent_events`, `agent_outputs`, `evaluation_results`, `memory_metadata`

## ChromaDB setup

On first boot a persistent client is created at `CHROMA_PATH` with collection `project_semantic_memory`.

## Authentication

Workspace routes require a Google OAuth session. The API sets an httpOnly cookie after `/api/auth/google/callback`.

Required server environment variables:

- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `SESSION_SECRET`
- `GOOGLE_REDIRECT_URI` (default `http://127.0.0.1:18765/api/auth/google/callback`)
- `FRONTEND_URL` (default `http://127.0.0.1:43123`)

If those are missing, Google login stays disabled. Email/password signup and login still work.

Local demo account (not Google, labeled on `/login`):

- Email: `demo@aegisforge.dev`
- Password: `AegisForge!2026`

Secrets never ship in the frontend bundle. Pytest sets `APP_ENV=test` so API tests do not require a Google account.

## Provider

The planner, coder, and reviewer call the configured provider. If the key is missing, the model is rejected, or the account quota is exhausted, the run fails with that error. The application does not substitute a local plan or local source files.

Start the backend with the provider values already in `.env`. This script does not print secrets and uses `BACKEND_PORT` from `.env` (default `18765`):

```powershell
powershell -File scripts\start-demo.ps1
```

The frontend `NEXT_PUBLIC_API_URL` must use that same port. Approve the plan when the run pauses, then open Live Preview after evaluation passes.

## Real API configuration

```
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=...
MODEL_NAME=openrouter/free
```

Restart the backend. Health should report the provider as configured.

## Running locally

1. Copy `.env.example` → `.env`
2. Start backend on port **18765**
3. Start frontend on port **43123**
4. Open the landing page (3D shelf) → Start development → Command Center

## Docker setup

```bash
docker compose up --build
```

Volumes persist SQLite, ChromaDB, and generated projects.

## Testing

```bash
cd backend
python -m pytest -q
```

```bash
cd frontend
npm test
```

Coverage includes missing API keys, workflow transitions, evaluation/feedback routing, invalid requests, and empty projects.

## API documentation

FastAPI auto-generates OpenAPI at `/docs` and `/redoc`.

Key routes:

- `POST /api/projects` `GET /api/projects` `GET /api/projects/{project_id}`
- `POST /api/workflow/run` `GET /api/workflow/{run_id}` `GET /api/workflow/{run_id}/status` `GET /api/workflow/{run_id}/plan` `POST /api/workflow/{run_id}/plan/approve` `POST /api/workflow/{run_id}/plan/reject` `POST /api/workflow/{run_id}/plan/modify`
- `GET /api/workflow/{run_id}/events` `GET /api/workflow/{run_id}/files` `GET /api/workflow/{run_id}/logs` `GET /api/workflow/{run_id}/stream` `POST /api/workflow/{run_id}/cancel`
- `GET /api/workflow/{run_id}/preview` `POST /api/workflow/{run_id}/preview/start` `POST /api/workflow/{run_id}/preview/restart` `POST /api/workflow/{run_id}/preview/stop` `GET /api/workflow/{run_id}/preview/status`
- `GET /api/memory/{project_id}` `POST /api/memory/search`
- `GET /api/evaluation/{run_id}`
- `GET /api/workflow/{run_id}/artifact` (zip; only after completed evaluation PASS with files on disk)
- `GET /api/projects/{project_id}/download` (zip; 404 if the workspace is empty)
- `GET /health`

## Project structure

```
frontend/     Next.js UI
backend/      FastAPI + agents + graph + memory + evaluation
data/         sqlite + chroma
generated_projects/
docker/       Dockerfiles
```

## Security notes

- Workspace path traversal is rejected
- Test execution is allowlisted (`python -m pytest`)
- Secrets are not logged
- CORS and rate limits are enabled
- Frontend never embeds API keys

## Troubleshooting

- **LLM provider not configured**: expected without `OPENAI_API_KEY`; use DEMO MODE
- **Empty file explorer**: run a workflow first
- **CORS errors**: add the UI origin to `CORS_ORIGINS`
- **pytest not found in tester**: install backend requirements (includes pytest)
- **Chroma permission errors**: ensure `data/chroma` is writable
