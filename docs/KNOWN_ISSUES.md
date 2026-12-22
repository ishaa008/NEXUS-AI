# Known issues

Problems we know about and have not fixed yet, with their impact and the planned fix.
Remove an entry when it is fixed (and note the fix in `DEVELOPMENT_LOG.md`).

| Issue | Impact | Plan |
|---|---|---|
| Embeddings are word hashes, not semantic | Paraphrases miss: "sign-in protection" does not find "MFA" | Roadmap 1.5 (needs model download approval or an embeddings key) |
| Live Claude answers untested | The Claude Console account has no API credits, so chat shows extracts | Add credits, then run roadmap 1.8 |
| No document-level permissions | Every member of an org can retrieve every document in it | Phase 2 |
| Background ingestion runs in the API process | A restart during processing can leave a document stuck in `processing` | Phase 3 (durable queue, recovery) |
| No database migrations tool | Schema changes rely on `create_all` plus a small add-column helper | Phase 8 (Alembic) |
| Login tokens last 60 minutes with no refresh | Users are signed out mid-session; tokens cannot be revoked early | Phase 2 |
| PDFs without a text layer fail | Scanned documents cannot be searched | Phase 3 (OCR) |
| Older chunks have no page numbers | Documents ingested before 2026-12-21 cite chunk numbers | Re-upload, or the Phase 3 re-index endpoint |
