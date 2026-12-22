# Development log

What changed, why, and how it was checked. Newest first. Each entry is one tested slice of
work; the plan lives in `IMPLEMENTATION_ROADMAP.md` and the reasoning in
`ARCHITECTURE_DECISIONS.md`.

## 2026-12-22 · Phase 1.5: local semantic embeddings (BAAI bge-small-en-v1.5)

**Before.** The dense half of hybrid search hashed words, so it could only match questions
that shared words with the document. "What sign-in protection beyond a passphrase is
required?" could not find the MFA rule.

**Changed.**
- `rag/embeddings.py`: `BGEEmbedder` (local ONNX model, loaded from the cache first, downloaded
  only if missing), separate `embed_query` with BGE's question instruction, `model_id` on every
  embedder, fallback to the hash embedder with `embedder_status()` for `/readyz`.
- `db/models.py`, `db/session.py`: `chunks.embedding_model` (nullable; added in place to
  existing databases, `NULL` = `hash-v1`). Ingestion records the model.
- `rag/retriever.py`: similarity only between vectors of the same model; `similarity` on each
  result; weighted fusion for semantic embedders (`NEXUS_FUSION`, `NEXUS_FUSION_ALPHA`).
- `rag/answer.py`: semantic matches above 0.55 count as evidence.
- `rag/reembed.py`: resumable, per-org, dry-run-able re-embed job that refuses to run degraded.
- `evaluation/benchmark.py`, `evals/golden_paraphrase.jsonl` (16 reworded + 4 unanswerable).
- `pyproject.toml` (fastembed), Dockerfile (model baked into the image), CI (model cache,
  paraphrase gate, hash-fallback gate), `.env.example`, README, RAG_DESIGN.

**Measured** (6-document corpus, top 5, LLM off):

| Set-up | Original set hit@1 / MRR | Paraphrase set hit@1 / hit@5 / MRR | Paraphrase evidence kept |
|---|---|---|---|
| Hash + BM25, RRF (before) | 1.00 / 1.00 | 0.375 / 0.875 / 0.58 | 13/16 |
| BGE + BM25, weighted 0.7 (now) | 1.00 / 1.00 | 0.875 / 1.00 / 0.94 | 16/16 |

Unanswerable questions given no sources: 2 of 4 both before and after (see KNOWN_ISSUES).

**Tested.** 68 API tests pass (12 new: versioning, cross-model isolation, missing model,
failed download, unknown model, re-embed resumability and org scope, refusal while degraded,
384-dim normalised vectors, meaning-based similarity, paraphrase retrieval, unrelated
question). Eval gates pass with BGE on both sets and with the hash fallback.

## 2026-12-22 · Phase 1, slice 1: follow-ups, citation integrity, multi-topic questions

**Before.** Retrieval used only the latest message, so a follow-up such as "what equipment do
they get?" lost its topic. A model could cite `[7]` with only 5 sources and the number stayed
in the answer. Questions spanning topics ("work remotely while on medical leave") could miss a
whole topic, and documents the question did not name were never searched for conflicting
rules. Keyword search treated "remotely" and "remote", or "policies" and "policy", as
different words.

**Changes.**

- *Follow-ups* (`rag/answer.py`): `is_follow_up` spots short questions or pointer words ("it",
  "that", "what about"); `retrieval_query` then retrieves on the previous question plus the new
  one. Claude still receives the full conversation. See ADR-003.
- *Citation integrity* (`rag/citations.py`, new): a streaming filter removes citation numbers
  that match no source, even when a marker arrives split across pieces. The chat `done` event
  now also reports `cited` (source numbers used) and `removed_citations` (count). The additions
  are backwards compatible. See ADR-004.
- *Multi-topic retrieval* (`rag/retriever.py`): light word normalisation for keyword search
  (plurals, -ly), a pass that adds the best chunk for any topic word the chosen sources do
  not cover yet (up to 3), and up to 2 relevant chunks from documents a question did not name.
- *Prompt* (`rag/prompt.py`): point out conflicts between sources and cite both sides; cite
  only numbers that exist.
- `pyproject.toml`: ruff allows fixture re-imports (F811) in tests only.

**Checks.** 56 API tests pass (15 new in `tests/test_assistant.py`: the medical-leave scenario
across four policies, follow-up detection and retrieval, split and invalid citation markers,
a fake `[42]` never reaching the saved answer, and a document that tries to close its
`<source>` tag and issue instructions). Retrieval eval: hit rate@5 1.0, MRR 1.0 (unchanged).
Web: type check and 6 tests pass. The real demo PDFs still retrieve the Q3 report's security
finding for the comparison question.

**Not verified.** Live Claude answers (the account has no API credits); the fake Claude in the
tests checks what is sent and how the stream is handled, not answer quality.

**Try it.** Ask "What does the remote work policy allow?", then "What equipment do they get?":
the second answer's sources come from the remote work policy.

## 2026-12-21 · Baseline work before the roadmap

PDF uploads fixed (pypdf made a core dependency), failed uploads can be retried, per-document
retrieval for comparison questions, page-numbered citations, Claude answers with a server-side
key and labelled fallbacks, clear "no API credits" message. Commits `5d6554e`, `538e9ec`,
`54143db`.
