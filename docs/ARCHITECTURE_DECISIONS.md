# Architecture decisions

Short records of decisions that shape the code: the context, the choice, and what it costs.
Newest last. `docs/ARCHITECTURE.md` describes the system as it is; this file records why.

## ADR-001: Claude for answer generation, key kept server-side (2026-12-21)

**Context.** Answers must be generated from retrieved documents, and the provider key must
never reach a browser. **Decision.** Keep the existing Anthropic SDK integration
(`rag/llm.py` is the only module that imports it). The key is read by `core/config.py` from
`ANTHROPIC_API_KEY` (environment or `.env`) and passed to the SDK client. **Consequences.**
The web app needs no AI configuration. If Claude is unavailable, chat returns quoted extracts
with the reason, so the product degrades instead of failing.

## ADR-002: Per-document coverage for multi-document questions (2026-12-21)

**Context.** A single global top-k let one document fill every slot. **Decision.** When a
question names two or more documents, or uses comparison words, rank each document
separately and interleave the results. **Consequences.** Comparison answers see every side;
such questions may use more than `top_k` chunks (at most 16).

## ADR-003: Conversation-aware retrieval without an extra model call (2026-12-22)

**Context.** Follow-ups such as "what about part-time staff?" carry their topic in earlier
turns, so retrieving on the last message alone finds the wrong passages. A common fix is to
have the LLM rewrite the question first, which adds a paid call and a second or two of
latency to every follow-up, and does nothing while the LLM is unavailable. **Decision.**
Detect follow-ups with simple rules (short questions, or words like "it", "that", "what about")
and retrieve on the previous question plus the new one. **Consequences.** Free, instant and
testable offline. It can miss follow-ups that change topic in unusual ways; LLM rewriting can
be added later behind a setting if evals show the need.

## ADR-004: Remove invalid citation numbers while streaming (2026-12-22)

**Context.** A model can write `[7]` when only 5 sources exist. Fixing the saved answer after
streaming would make the saved text differ from what the user watched appear. **Decision.**
Filter the stream itself: hold back text that could be the start of a citation marker until
the marker is complete, then pass it on only if it names a real source. **Consequences.**
Users never see a citation that points nowhere; a filtered marker is counted and logged so
citation accuracy can be measured.

## ADR-005: Local BGE-small embeddings, versioned per chunk (2026-12-22)

**Context.** The hash embedder only matches shared words, so paraphrases fail: on 16 reworded
questions the right document ranked first 6 times. Documents are confidential, so the user
ruled out sending text to an embeddings API.

**Decision.** Run BAAI `bge-small-en-v1.5` locally with ONNX Runtime (`fastembed`), download it
once into a fixed cache folder, and record the model id on every chunk. Compare vectors only
within one model. Fall back to the hash embedder if the model cannot be loaded. Keep BM25, and
merge with a weighted score mix (0.7 meaning, 0.3 keywords) instead of RRF when the embedder is
semantic. Re-embed existing chunks with an explicit, resumable job, not automatically at start.

**Why this model.** It is the smallest widely used retrieval model with strong English
benchmark results (384 dimensions, the same size the database already stored), it is ~67 MB
quantised and fast on CPU, and `fastembed` needs no PyTorch (a few hundred MB smaller install).
Larger models (bge-base, e5-large) cost 3 to 10 times the memory and time for gains this corpus
cannot measure yet.

**Why weighted fusion.** Measured on the paraphrase set: RRF hit@1 0.75, weighted 0.5 0.81,
0.7 0.875, 0.85 0.94. 0.7 was chosen rather than 0.85 because keyword matching still matters
for exact terms (codes, figures, names) that this small set does not test; revisit with the
roadmap 1.7 eval.

**Why an explicit re-embed job.** Re-embedding at start-up would delay every start after a
model change and could half-finish. Until the job runs, older chunks are still found by
keyword search, so nothing breaks in between.

**Consequences.** The first start needs network access (or a copied cache folder). The API
uses ~150 MB more memory. Changing model later is a setting plus one re-embed run.

