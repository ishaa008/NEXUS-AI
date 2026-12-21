# Evaluation

## What's measured

| Metric | Meaning | Needs LLM |
|---|---|---|
| `hit_rate@k` | Share of questions where an expected document is in the top k | no |
| `mrr` | Mean reciprocal rank of the first expected document | no |
| `keyword_recall` | Share of expected keywords present in the generated answer | yes |
| `citation_rate` | Share of answers containing at least one `[n]` citation | yes |

Cases with no `expected_titles` (e.g. unanswerable questions) are excluded from retrieval metrics; they exist to check that the answer says the documents don't cover it.

## Golden set format

`evals/golden.jsonl`, one case per line:

```json
{"id": "pto-rollover", "question": "Can I carry unused vacation days into next year?", "expected_titles": ["pto-policy.md"], "expected_keywords": ["10"]}
```

`evals/corpus/` holds the documents those cases refer to. The sample corpus is a fictional company's policies; replace it with a representative, non-sensitive slice of your real documents as soon as you have one, and write cases from real user questions.

## Running

```bash
cd apps/api
python -m nexus.evaluation.cli --corpus ../../evals/corpus --golden ../../evals/golden.jsonl
python -m nexus.evaluation.cli ... --answers --out results.json   # calls Claude, costs tokens
```

The CLI ingests the corpus into a throwaway SQLite database, so it never touches real data. CI runs the retrieval-only mode with `--min-hit-rate 0.9 --min-mrr 0.8`.

Org admins can also evaluate against their own documents with `POST /api/v1/evaluation/runs`; results are stored per org.

## Using it

- Change one retrieval parameter at a time (chunk size, overlap, top_k, embedder) and compare metrics against `main`.
- The sample set is small and easy: perfect scores on it don't mean much. Grow it to 50–200 cases, including paraphrases, multi-document questions and unanswerable ones, before trusting small differences.
- Keyword recall is a cheap proxy. For answer quality, add an LLM-graded faithfulness check (does every cited claim appear in its source?) once the set is stable.
