"""Compare retrieval set-ups on the same corpus and golden sets.

    python -m nexus.evaluation.benchmark --corpus ../../evals/corpus \\
        --golden ../../evals/golden.jsonl ../../evals/golden_paraphrase.jsonl

For each embedder the corpus is ingested once into a throwaway database. Each fusion set-up
is then scored with:

- hit@1, hit@5, MRR: is an expected document ranked first / in the top 5, and how high;
- evidence: for answerable questions, does an expected document survive into the chunks
  chat would give the model; for unanswerable ones, does chat correctly get no chunks;
- similarity of the best expected chunk (answerable) and the best chunk at all
  (unanswerable), used to choose `semantic_evidence_threshold`.

Set NEXUS_DATABASE_URL to a throwaway database before running: it is wiped.
"""

import argparse
import json
import statistics
from pathlib import Path

CONFIGS = {
    "keyword+hash (before)": ("hash", "rrf", None),
    "bge, auto (default)": ("bge-small-en-v1.5", "auto", 0.7),
    "bge, rrf": ("bge-small-en-v1.5", "rrf", None),
    "bge, weighted 0.5": ("bge-small-en-v1.5", "weighted", 0.5),
    "bge, weighted 0.7": ("bge-small-en-v1.5", "weighted", 0.7),
    "bge, weighted 0.85": ("bge-small-en-v1.5", "weighted", 0.85),
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--golden", nargs="+", required=True)
    ap.add_argument("--k", type=int, default=5)
    args = ap.parse_args(argv)

    from nexus.core.config import get_settings
    from nexus.db.models import Document, Organization
    from nexus.db.session import Base, SessionLocal, engine
    from nexus.ingestion.parsers import detect_mime
    from nexus.ingestion.pipeline import ingest
    from nexus.rag.answer import plan_answer
    from nexus.rag.embeddings import get_embedder
    from nexus.rag.retriever import retrieve

    settings = get_settings()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    def use(model: str, fusion: str, alpha: float | None) -> None:
        settings.embedding_model, settings.fusion = model, fusion
        if alpha is not None:
            settings.fusion_alpha = alpha
        get_embedder.cache_clear()

    orgs: dict[str, str] = {}
    for model in dict.fromkeys(m for m, _, _ in CONFIGS.values()):
        use(model, "rrf", None)
        with SessionLocal() as db:
            org = Organization(name=f"bench-{model}")
            db.add(org)
            db.commit()
            for path in sorted(Path(args.corpus).iterdir()):
                data = path.read_bytes()
                doc = Document(
                    org_id=org.id,
                    title=path.name,
                    mime_type=detect_mime(path.name, None),
                    size_bytes=len(data),
                    content_hash=f"{model}:{path.name}",
                )
                db.add(doc)
                db.commit()
                ingest(db, doc, data)
            orgs[model] = org.id

    results = {}
    for name, (model, fusion, alpha) in CONFIGS.items():
        use(model, fusion, alpha)
        for golden in args.golden:
            cases = [json.loads(line) for line in Path(golden).read_text().splitlines() if line]
            ranks, evid, refused, sim_ans, sim_none = [], [], [], [], []
            with SessionLocal() as db:
                for c in cases:
                    expected = set(c["expected_titles"])
                    plan = plan_answer(db, orgs[model], c["question"])
                    if not expected:
                        refused.append(not plan.chunks)
                        sims = [h.similarity for h in retrieve(db, orgs[model], c["question"], 1)]
                        sim_none.append(sims[0] if sims and sims[0] is not None else None)
                        continue
                    titles = [h.title for h in retrieve(db, orgs[model], c["question"], args.k)]
                    rank = next((i for i, t in enumerate(titles, 1) if t in expected), None)
                    ranks.append(rank)
                    evid.append(any(ch.title in expected for ch in plan.chunks))
                    best = [
                        h.similarity
                        for h in retrieve(db, orgs[model], c["question"], 50)
                        if h.title in expected and h.similarity is not None
                    ]
                    sim_ans.append(max(best) if best else None)
            n = len(ranks)
            row = {
                "hit@1": round(sum(r == 1 for r in ranks) / n, 3) if n else None,
                f"hit@{args.k}": round(sum(r is not None for r in ranks) / n, 3) if n else None,
                "mrr": round(sum(1 / r for r in ranks if r) / n, 3) if n else None,
                "evidence_kept": round(sum(evid) / n, 3) if n else None,
                "unanswerable_refused": f"{sum(refused)}/{len(refused)}" if refused else None,
            }
            if model != "hash" and fusion == "rrf":
                a = [x for x in sim_ans if x is not None]
                u = [x for x in sim_none if x is not None]
                row["similarity_answerable_min_median"] = (
                    [round(min(a), 3), round(statistics.median(a), 3)] if a else None
                )
                row["similarity_unanswerable_max"] = round(max(u), 3) if u else None
            results.setdefault(name, {})[Path(golden).name] = row
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
