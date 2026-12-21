# Nexus AI

Ask questions across your organization's documents. Nexus ingests files, indexes them for hybrid search, and answers with Claude, citing the passages it used. Each organization's data is isolated, every sensitive action is audited, and retrieval quality is measured against a golden set on every pull request.

```
nexus-ai/
├─ apps/web/        Next.js app (app/, components/, lib/, tests/)
├─ apps/api/src/nexus/
│    core/ db/ auth/ orgs/ documents/ ingestion/ rag/
│    chat/ search/ agents/ evaluation/ monitoring/ audit/ settings/
├─ evals/           golden dataset + sample corpus
├─ infra/           Dockerfiles, docker-compose, deploy configs
├─ docs/            ARCHITECTURE, RAG_DESIGN, SECURITY, EVALUATION
└─ .github/workflows/  .env.example  README.md
```

## Quick start (no Docker)

Needs Python 3.11+ and Node 22+.

```bash
cp .env.example .env          # set NEXUS_JWT_SECRET at least

# API on :8000
cd apps/api
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev,pdf]"
uvicorn nexus.main:app --reload --env-file ../../.env

# Web on :3000 (second terminal)
cd apps/web
npm install
npm run dev
```

Open http://localhost:3000, create an account, upload a few files from `evals/corpus/`, and ask a question. API docs are at http://localhost:8000/docs.

**Claude credentials.** On your own machine, run `ant auth login` (browser sign-in to a Claude Console account; no key to copy), or set `ANTHROPIC_API_KEY` in `.env`. Deployed environments need `ANTHROPIC_API_KEY` from the host's secret store. With `NEXUS_LLM_ENABLED=false` everything works without credentials: chat returns extracts instead of generated answers and the research agent is disabled.

## Full stack with Docker

```bash
docker compose -f infra/docker-compose.yml --env-file .env up --build
```

Postgres (with pgvector available), the API and the web app, bound to localhost only.

## Tests and evals

```bash
cd apps/api && pytest -q && ruff check src tests
python -m nexus.evaluation.cli --corpus ../../evals/corpus --golden ../../evals/golden.jsonl
cd apps/web && npm run typecheck && npm test
```

The eval command is deterministic and offline; CI fails the build if retrieval hit-rate@5 drops below 0.9 or MRR below 0.8. Add `--answers` to also score generated answers with the live model. See [docs/EVALUATION.md](docs/EVALUATION.md).

## API at a glance

All routes are under `/api/v1` and need `Authorization: Bearer <token>`; org-scoped routes also need `X-Org-Id`.

| Area | Routes |
|---|---|
| auth | `POST /auth/register`, `POST /auth/login`, `GET /auth/me` |
| orgs | `POST /orgs`, `GET/POST /orgs/current/members` |
| documents | `POST /documents` (multipart), `GET /documents`, `GET /documents/{id}`, `GET /documents/{id}/chunks`, `DELETE /documents/{id}` |
| search | `GET /search?q=&k=` |
| chat | `POST/GET /chat/conversations`, `GET/POST /chat/conversations/{id}/messages` (SSE stream) |
| agents | `POST /agents/research` |
| evaluation | `POST/GET /evaluation/runs` |
| audit | `GET /audit` |
| settings | `GET/PUT /settings` |
| monitoring | `GET /healthz`, `/readyz`, `/metrics` (unprefixed) |

## Roles

`viewer` reads, searches and chats; `member` also uploads and runs agents; `admin` also deletes documents, manages members and settings, runs evals and reads the audit log; `owner` can add other owners.

## Where to go next

The starter makes deliberate simplifications, each marked in code and listed in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#starter-simplifications): in-process ingestion instead of a queue, a hashing embedder instead of a real embedding model, brute-force retrieval instead of pgvector, `create_all` instead of migrations, and a token in localStorage instead of an httpOnly cookie.
