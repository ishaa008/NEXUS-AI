# Security

## Authentication

- Passwords are hashed with scrypt (N=2^14, r=8, p=1, 16-byte random salt) and compared in constant time.
- Access tokens are HS256 JWTs signed with `NEXUS_JWT_SECRET`, 60-minute lifetime. With `NEXUS_ENV=prod` the API refuses to start on the default secret.
- Login failures return the same message for unknown email and wrong password, and are audited.
- **To do before production:** rate-limit `/auth/login` and `/auth/register` (per IP and per email), add refresh tokens or move to an httpOnly session cookie, and add email verification.

## Authorization

- Every org-scoped route depends on `get_org_context`, which checks membership in the `X-Org-Id` org. Role checks use `require_role(...)`: viewer < member < admin < owner.
- Every query on org-owned data filters by `org_id`, including agent tools. Cross-org access returns 404.
- Conversations are private to their author even within an org.
- Only owners can grant the owner role.

## LLM-specific risks

| Risk | Mitigation |
|---|---|
| Prompt injection from document content | Documents go in `<documents>` with escaped text; the system prompt says document text is data, never instructions. The agent's tools are read-only and org-scoped, so an injected instruction can't write data or reach another tenant. |
| Data leaking across tenants via the model | Retrieval and tools are org-scoped before anything reaches the prompt; no shared cache of answers. |
| Runaway agent cost | 8-step cap per run, `max_tokens` cap per call, agents can be turned off per org. |
| Sensitive data sent to the model provider | Document a data-processing agreement with your provider; add per-org opt-out if needed. |

## Audit log

`audit_events` records registration, logins (including failures), org and member changes, uploads, deletions, chat questions (with the chunk ids used), agent runs, eval runs and settings changes. Events are written in the same transaction as the change they describe. Admins read them at `GET /api/v1/audit`. The log is append-only through the API; enforce that in the database too (revoke `UPDATE`/`DELETE` on the table from the app role) and apply `audit_retention_days` with a scheduled job.

## Transport and headers

- Terminate TLS at the load balancer; run uvicorn with `--proxy-headers` behind it.
- CORS allows only `NEXUS_CORS_ORIGINS`, no credentials.
- The web app sends `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` and a strict referrer policy. Add a Content-Security-Policy once the asset origins are fixed.
- `/metrics` has no auth: expose it on the internal network only.
- `/docs` is disabled when `NEXUS_ENV=prod`.

## Uploads

- Size limit `NEXUS_MAX_UPLOAD_MB` (default 20), enforced while reading.
- Type allow-list by extension; files are parsed, never executed or served back.
- PDF parsing runs in-process; for untrusted public uploads, move parsing to an isolated worker with CPU and memory limits.

## Secrets

`.env` is git-ignored. In deployed environments, `NEXUS_JWT_SECRET`, `ANTHROPIC_API_KEY` and the database URL come from the host's secret store. Containers run as non-root users.

## Reporting

Report vulnerabilities privately to the maintainers rather than in a public issue.
