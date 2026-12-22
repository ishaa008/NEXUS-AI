# Implementation roadmap

How Nexus grows from a working starter into a pilot-ready enterprise product. Phases run in
order; each item is built, tested and logged in `DEVELOPMENT_LOG.md` before the next starts.
Status: **done**, **in progress**, **next**, **planned**, **blocked** (with the reason).

## Where Nexus is today (baseline, 2026-12-22)

| Area | What exists | Main gaps |
|---|---|---|
| Stack | FastAPI + SQLAlchemy (SQLite dev / Postgres+pgvector in Docker), Next.js 16 + React 19 | No migrations tool, background work runs in-process |
| Auth | Email + password (scrypt), JWT (60 min), org roles viewer < member < admin < owner | No MFA, email verification, password reset, refresh/revocation, rate limiting |
| Tenancy | Every query filtered by `org_id` from the `X-Org-Id` header + membership check | No document-level permissions inside an org |
| Documents | TXT, MD, HTML, PDF (text layer), page numbers for PDF chunks, duplicate detection, failed-upload retry | No DOCX/XLSX/PPTX, OCR, versions, folders, tags, preview, re-index endpoint |
| RAG | Hash embeddings + BM25 with RRF (BGE-small since Phase 1.5), per-document coverage for comparisons, evidence filter, page citations | Embeddings are not semantic, no reranker, follow-ups ignore context |
| LLM | Claude (`claude-opus-5-5`) streaming via the Anthropic SDK, server-side key, labelled fallback | Account has no API credits yet, so live answers are untested |
| UI | Login, Chat, Search, Documents, Research agent | No dashboard, viewer, team/settings/analytics/security/audit pages |
| Quality | 41 API tests, 6 web tests, retrieval eval gate in CI (hit rate, MRR) | No faithfulness, citation-accuracy or multi-document recall metrics |

## Phase 1: AI assistant and RAG reliability

| # | Item | Status |
|---|---|---|
| 1.1 | Follow-up questions use the conversation for retrieval | done |
| 1.2 | Citation integrity: drop citation numbers that match no source, while streaming | done |
| 1.3 | Multi-topic questions retrieve evidence for every aspect, across documents | done |
| 1.4 | Contradiction and gap reporting in the prompt | done |
| 1.5 | Semantic embeddings (local model or embeddings API) + re-embedding job | **done** 2026-12-22: local BGE-small, versioned vectors, resumable re-embed job, paraphrase benchmark (ADR-005); title-only comparison regression fixed the same day |
| 1.6 | Reranking stage over the top ~30 candidates | planned (after 1.5) |
| 1.7 | Multi-document recall in the eval gate | next |
| 1.8 | Live answer verification with Claude | **blocked**: Claude Console account needs API credits |

## Phase 2: Security and permissions

Document-level permissions (groups/departments, enforced in retrieval SQL), API rate limiting,
refresh tokens with session revocation, password reset and email verification (needs an email
provider), TOTP-based MFA, upload hardening (size, type sniffing, zip-bomb limits), prompt-
injection tests, secure deletion that removes chunks and audit-logs it, retention settings.

## Phase 3: Document intelligence

DOCX, XLSX, PPTX parsers; OCR for scanned PDFs (needs Tesseract installed); table extraction;
statuses UPLOADED / PROCESSING / INDEXED / FAILED; re-index and recovery endpoints; versions
with change detection between versions; folders, tags, expiry dates; durable job queue.

## Phase 4: Premium frontend

Design system, dashboard with real metrics, document viewer with clickable citations that jump
to the page and highlight the passage, knowledge base management, team, settings, security
center, audit log and profile pages; responsive and accessible.

## Phase 5: Comparison, research and summarization

Version-to-version and document-to-document comparison reports with citations; structured
research reports; executive summaries, risks and action items.

## Phase 6: Agents and knowledge graph

Specialist assistants (HR, Finance, Legal, Compliance, Operations) as scoped presets over the
existing permission-aware tools; approval step for any action that changes data or leaves the
system; entity and relation extraction into a graph of documents, departments and concepts.

## Phase 7: Customer and organization management

Invitations, departments, role management UI, branding, usage limits and AI usage tracking,
data export, organization deletion. Google Workspace / Entra ID / Slack / Teams only when real
credentials are available.

## Phase 8: Analytics, AI quality and production readiness

Answer faithfulness, citation accuracy, hallucination and unanswerable detection rates,
latency, token usage and cost per request, analytics dashboard from stored data, durable
queue, Alembic migrations, object storage, error tracking, backups, final security review.
