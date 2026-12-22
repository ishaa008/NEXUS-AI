# Development log

What changed, why, and how it was checked. Newest first. Each entry is one tested slice of
work; the plan lives in `IMPLEMENTATION_ROADMAP.md` and the reasoning in
`ARCHITECTURE_DECISIONS.md`.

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
