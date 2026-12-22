# Known issues

Problems we know about and have not fixed yet, with their impact and the planned fix.
Remove an entry when it is fixed (and note the fix in `DEVELOPMENT_LOG.md`).

| Issue | Impact | Plan |
|---|---|---|
| Unanswerable questions on a familiar topic still get sources | 2 of 4 off-topic questions in the paraphrase set ("dress code for client meetings", "pension") retrieve loosely related passages through shared words; Claude is told to say the answer is missing, but the extract fallback shows the passages | Roadmap 1.6 (reranker with a relevance cut-off) |
| Embedding model is English only | bge-small-en-v1.5 handles other languages poorly; keyword search still works | Swap the model by setting `NEXUS_EMBEDDING_MODEL` and re-embedding, when a multilingual need appears |
| Title-only comparisons of long documents see part of each | "Compare A with B" includes short documents whole, but a document over 8 chunks contributes the 8 passages closest to the other document; a finding unlike anything in the other document can be left out | Phase 5 (per-document summaries for whole-document comparisons) |
| Benchmark corpus is small | 6 documents, 31 questions: the numbers show direction, not production quality | Roadmap 1.7 (larger multi-document eval) |
| Embedding runs in the API process | Ingesting large documents uses API CPU (about 30 chunks a second on a laptop) | Phase 3 (background worker) |
| Live Claude answers untested | The Claude Console account has no API credits, so chat shows extracts | Add credits, then run roadmap 1.8 |
| No document-level permissions | Every member of an org can retrieve every document in it | Phase 2 |
| Background ingestion runs in the API process | A restart during processing can leave a document stuck in `processing` | Phase 3 (durable queue, recovery) |
| No database migrations tool | Schema changes rely on `create_all` plus a small add-column helper | Phase 8 (Alembic) |
| Login tokens last 60 minutes with no refresh | Users are signed out mid-session; tokens cannot be revoked early | Phase 2 |
| PDFs without a text layer fail | Scanned documents cannot be searched | Phase 3 (OCR) |
| Older chunks have no page numbers | Documents ingested before 2026-12-21 cite chunk numbers | Re-upload, or the Phase 3 re-index endpoint |
