# Architecture

## Components

```
 Browser ──► apps/web (Next.js) ──HTTP/SSE──► apps/api (FastAPI) ──► Postgres
                                                   │
                                                   └──► Claude API (answers, agent)
```

**apps/web** is a client-rendered Next.js app. It holds a bearer token and the selected org id, calls the API directly, and renders streamed chat answers by parsing Server-Sent Events (`lib/sse.ts`).

**apps/api** is a single FastAPI service. Modules map one-to-one to the folders in `src/nexus/`:

| Module | Responsibility |
|---|---|
| `core` | settings (`NEXUS_*` env vars), JSON logging with request ids, error types |
| `db` | SQLAlchemy engine/session, all models |
| `auth` | scrypt password hashing, JWT issue/verify, `OrgContext` dependency, role checks |
| `orgs` | create orgs, list/add members |
| `documents` | upload, list, read chunks, delete |
| `ingestion` | parse (text, Markdown, HTML, PDF) → chunk → embed → store |
| `rag` | embeddings, hybrid retriever, prompt assembly, Claude wrapper, answer pipeline |
| `chat` | conversations, messages, SSE answer streaming |
| `search` | retrieval-only search endpoint |
| `agents` | bounded research agent with org-scoped tools |
| `evaluation` | golden-set metrics, API runs, offline CLI used by CI |
| `monitoring` | health, readiness, Prometheus-format metrics, request logging middleware |
| `audit` | append-only audit events, admin read API |
| `settings` | per-org settings with a strict schema |

## Request flow: asking a question

1. `get_org_context` verifies the JWT, then the caller's membership in `X-Org-Id`.
2. `plan_answer` loads org settings, runs hybrid retrieval scoped to the org, and assembles the system prompt, the last few turns, and a user turn containing the numbered sources.
3. The user message and an audit event (which chunks were used) are committed.
4. The response streams: one `citations` event, many `delta` events, then `done` (or `error`). The assistant message is saved with its citations when the stream completes.

## Tenancy

The organization is the tenancy boundary. Every org-owned table carries `org_id`, and every query on those tables filters by `OrgContext.org_id` — including inside agent tools. A request for another org's resource returns 404 (not 403) so ids are not confirmed. `tests/test_api.py::test_tenant_isolation` guards this; add a case there for each new org-scoped route.

## Claude usage

`rag/llm.py` is the only module that imports the Anthropic SDK. Defaults: `claude-opus-5-5`, effort `medium` (`NEXUS_LLM_EFFORT`), adaptive thinking (the model default), streaming for chat, and server-side refusal fallbacks (`NEXUS_LLM_FALLBACKS`). A refusal or truncated answer is surfaced to the user as a short notice, and API failures become a 503 or an SSE `error` event.

The research agent is a manual tool loop in `agents/runner.py`: it runs inside the API because its three tools only read this service's database, and it is capped at 8 steps. If agents later need a sandbox (code execution, files, long-running jobs), Claude Managed Agents can host the loop and the sandbox instead, with these tools exposed as custom tools.

## Starter simplifications

Each is deliberate and marked in code. Replace them in roughly this order as usage grows:

| Simplification | Where | Replace with |
|---|---|---|
| `Base.metadata.create_all` at startup | `main.py` | Alembic migrations run as a deploy step |
| Ingestion in FastAPI `BackgroundTasks` (lost on restart) | `ingestion/pipeline.py` | A queue (e.g. Postgres-backed job table, SQS, Redis) + worker; keep `ingest()` as the job body |
| Hashing embedder | `rag/embeddings.py` | A real embedding model behind the same `Embedder` protocol; re-embed on change |
| Brute-force retrieval in Python | `rag/retriever.py` | pgvector HNSW for dense + Postgres full-text for lexical, fused the same way |
| Raw upload bytes not stored | `documents/router.py` | Object storage (S3/GCS) so documents can be re-ingested |
| Token in `localStorage` | `apps/web/lib/api.ts` | httpOnly, SameSite cookie set by a Next.js route handler |
| In-process metrics | `monitoring/metrics.py` | `prometheus_client` / OpenTelemetry |
| Member add requires an existing account | `orgs/router.py` | Email invitations |
