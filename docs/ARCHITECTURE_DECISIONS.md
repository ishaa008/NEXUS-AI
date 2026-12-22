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
