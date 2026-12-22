# Development log

What changed, why, and how it was checked. Newest first. Each entry is one tested slice of
work; the plan lives in `IMPLEMENTATION_ROADMAP.md` and the reasoning in
`ARCHITECTURE_DECISIONS.md`.

## 2026-12-22 · Phase 1.5 fix: title-only comparisons

**Problem.** "Compare the handbook with the Q3 report" names two documents but no topic. After
the switch to BGE the Q3 report's key finding ("7 inactive accounts") was no longer reliably
retrieved: on the longer wording "...employee handbook with the Q3 product operations report"
it was missing.

**Root cause.**
1. With no topic words left after removing the title words, each document was ranked against
   the bare question. Every chunk is about equally similar to it (BGE 0.58 to 0.62 on the Q3
   report), so the order was noise and the finding, 5th, fell outside the 4-chunk share each
   document gets. Under keyword-only search the scores were tied (0.016), so it had been
   included by chance, not by design.
2. "handbook" alone did not name the handbook (two title words were required), so the exact
   question was not treated as a two-document comparison at all: the handbook got 1 chunk.
3. Found on the way: with no topic words, the "other documents" check passed for every
   document, so up to 2 chunks of unrelated documents could be added. Not visible with only
   two documents in the org.
4. Also found: keyword-only rankings have many ties and the database returned rows in no fixed
   order, so keyword-only eval results drifted between runs (paraphrase MRR 0.55 to 0.64).

**Changed** (`rag/retriever.py`, comment in `rag/answer.py`):
- Title-only comparisons give each named document an equal share of the 16-chunk budget
  (8 each for two; all of a short document), ranked by how closely each passage matches a
  passage in the other document, so shared subjects come first.
- In comparison wording, one title word that appears in no other title names a document.
  Outside comparisons the two-word rule is unchanged.
- Other documents are only added for a shared topic word.
- Candidates are read in a fixed order (title, id, position), so ties break the same way.

**Evidence cutoff (0.55).** On its own it would reject relevant passages here: 5 of the 14
chosen for the exact question score 0.475 to 0.55 and share no word with it in their text.
They are kept because the evidence check also counts the title, and a document is only named
when the question uses its title words. That dependency is now documented in
`_with_evidence` and tested.

**Tested.** `tests/test_comparison.py` (22 tests, each under the hash and BGE embedders): the
exact question on short and long (5+ chunk) documents asserts "7 inactive accounts" reaches
the answer; full-title and topic comparisons; equal shares; no unrelated document; no passage
cut by the evidence filter; single-word naming only when comparing. On the previous retriever 6 of
them fail (the long-document test under both embedders, full-title, unrelated-document and
single-word naming). 90 API tests and 6 web tests pass. Evals,
deterministic over 3 runs each: original set hit@5 1.0 / MRR 1.0 (hash and BGE); paraphrase
set BGE hit@5 1.0 / MRR 0.94, hash 0.875 / 0.55. Real PDFs, both orgs: both title-only
wordings return 7 + 7 passages including the finding; the topical comparison 4 + 4 with it.

**Correction.** The Phase 1.5 entry reported the keyword-only paraphrase MRR as 0.58; that was
one draw of the drift in point 4. With a fixed order it is 0.55 (hit@1 0.31).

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
| Hash + BM25, RRF (before) | 1.00 / 1.00 | 0.375 / 0.875 / 0.58 (0.31 / 0.875 / 0.55 with fixed tie order, see fix entry) | 13/16 |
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
