"""Bring stored chunk vectors up to the active embedding model.

    python -m nexus.rag.reembed            # all orgs
    python -m nexus.rag.reembed --dry-run  # only count what would change
    python -m nexus.rag.reembed --org <id>

Only chunks whose recorded model differs from the active one are touched, in batches that
commit as they go: safe to interrupt and re-run, and a second run finds nothing to do. It
refuses to run while the configured model has fallen back to the hash embedder, so a failed
model load can never overwrite good vectors with weaker ones. Chunk text, ids and order are
not changed, so citations and document ids stay valid.
"""

import argparse
import json
import sys
from dataclasses import asdict, dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from nexus.core.logging import get_logger
from nexus.db.models import Chunk, Document
from nexus.db.session import SessionLocal, init_db
from nexus.rag.embeddings import HASH_MODEL_ID, embedder_status, get_embedder

log = get_logger(__name__)
BATCH_SIZE = 64


@dataclass
class ReembedResult:
    model: str
    stale_before: int
    updated: int
    dry_run: bool


def _stale(model_id: str, org_id: str | None):
    if model_id == HASH_MODEL_ID:
        cond = Chunk.embedding_model.is_not(None) & (Chunk.embedding_model != model_id)
    else:
        cond = or_(Chunk.embedding_model.is_(None), Chunk.embedding_model != model_id)
    return (cond & (Chunk.org_id == org_id)) if org_id else cond


def count_stale(db: Session, org_id: str | None = None) -> int:
    model_id = get_embedder().model_id
    return db.scalar(select(func.count()).select_from(Chunk).where(_stale(model_id, org_id)))


def reembed(
    org_id: str | None = None, dry_run: bool = False, batch_size: int = BATCH_SIZE
) -> ReembedResult:
    status = embedder_status()
    if status["degraded"]:
        raise RuntimeError(
            f"embedding model {status['configured']!r} is not loaded (using "
            f"{status['active']!r}); fix that before re-embedding"
        )
    embedder = get_embedder()
    with SessionLocal() as db:
        before = count_stale(db, org_id)
    if dry_run or before == 0:
        return ReembedResult(embedder.model_id, before, 0, dry_run)

    updated = 0
    while True:
        with SessionLocal() as db:
            rows = db.execute(
                select(Chunk, Document.title)
                .join(Document, Document.id == Chunk.document_id)
                .where(_stale(embedder.model_id, org_id))
                .order_by(Chunk.id)
                .limit(batch_size)
            ).all()
            if not rows:
                break
            # Same text the ingestion pipeline embeds, so old and new chunks are consistent.
            vectors = embedder.embed([f"{title}\n{c.text}" for c, title in rows])
            for (chunk, _), vec in zip(rows, vectors, strict=True):
                chunk.embedding = vec
                chunk.embedding_model = embedder.model_id
            db.commit()
            updated += len(rows)
            log.info("re-embedded batch", extra={"data": {"updated": updated, "of": before}})
    return ReembedResult(embedder.model_id, before, updated, dry_run)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--org", help="only this organization id")
    ap.add_argument("--dry-run", action="store_true", help="count stale chunks, change nothing")
    args = ap.parse_args(argv)
    init_db()  # adds the embedding_model column to older databases
    try:
        result = reembed(args.org, args.dry_run)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(asdict(result), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
