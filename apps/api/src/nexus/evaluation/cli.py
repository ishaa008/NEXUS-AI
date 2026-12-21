"""Offline eval: ingest a corpus into a throwaway DB, run the golden set, gate on thresholds.

    python -m nexus.evaluation.cli --corpus ../../evals/corpus --golden ../../evals/golden.jsonl

Retrieval-only by default (no network, deterministic) so it can run in CI on every PR.
Add --answers to also score generated answers with the live LLM.
"""

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--corpus", required=True, type=Path)
    p.add_argument("--golden", required=True, type=Path)
    p.add_argument("--k", type=int, default=5)
    p.add_argument("--answers", action="store_true", help="also score LLM answers")
    p.add_argument("--min-hit-rate", type=float, default=0.0)
    p.add_argument("--min-mrr", type=float, default=0.0)
    p.add_argument("--out", type=Path, help="write full results JSON here")
    args = p.parse_args(argv)

    tmp = tempfile.mkdtemp(prefix="nexus-eval-")
    os.environ["NEXUS_DATABASE_URL"] = f"sqlite:///{Path(tmp, 'eval.db').as_posix()}"
    if not args.answers:
        os.environ["NEXUS_LLM_ENABLED"] = "false"

    # Imported after the env is set: the engine binds to NEXUS_DATABASE_URL at import.
    from nexus.db.models import Document, Organization
    from nexus.db.session import SessionLocal, init_db
    from nexus.evaluation.runner import EvalCase, run_eval
    from nexus.ingestion.parsers import detect_mime
    from nexus.ingestion.pipeline import ingest

    init_db()
    cases = [
        EvalCase.model_validate_json(line)
        for line in args.golden.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    with SessionLocal() as db:
        org = Organization(name="eval")
        db.add(org)
        db.commit()
        for path in sorted(args.corpus.iterdir()):
            if not path.is_file():
                continue
            data = path.read_bytes()
            doc = Document(
                org_id=org.id,
                title=path.name,
                mime_type=detect_mime(path.name, None),
                size_bytes=len(data),
                content_hash=hashlib.sha256(data).hexdigest(),
            )
            db.add(doc)
            db.commit()
            ingest(db, doc, data)
            if doc.status != "ready":
                print(f"ingest failed: {path.name}: {doc.error}", file=sys.stderr)
        metrics, results = run_eval(db, org.id, cases, k=args.k, with_answers=args.answers)

    print(json.dumps(metrics, indent=2))
    for r in results:
        if r["scored"] and not r["hit"]:
            print(f"MISS {r['id']}: got {r['retrieved'][:3]}", file=sys.stderr)
    if args.out:
        args.out.write_text(json.dumps({"metrics": metrics, "results": results}, indent=2))

    failed = []
    if metrics[f"hit_rate@{args.k}"] < args.min_hit_rate:
        failed.append(f"hit_rate@{args.k} {metrics[f'hit_rate@{args.k}']} < {args.min_hit_rate}")
    if metrics["mrr"] < args.min_mrr:
        failed.append(f"mrr {metrics['mrr']} < {args.min_mrr}")
    for f in failed:
        print(f"GATE FAILED: {f}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
