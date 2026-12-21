import math
from collections import Counter
from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.db.models import Chunk, DocStatus, Document
from nexus.rag.embeddings import cosine, get_embedder, tokenize


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    title: str
    ordinal: int
    text: str
    score: float

    def to_dict(self) -> dict:
        return asdict(self)


def _bm25_scores(query_toks: list[str], docs: list[list[str]], k1=1.5, b=0.75) -> list[float]:
    n = len(docs)
    if n == 0:
        return []
    avgdl = sum(len(d) for d in docs) / n or 1.0
    df = Counter(t for d in docs for t in set(d))
    scores = []
    for d in docs:
        tf = Counter(d)
        s = 0.0
        for t in set(query_toks):
            if t not in tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / avgdl))
        scores.append(s)
    return scores


def retrieve(
    db: Session,
    org_id: str,
    query: str,
    top_k: int = 6,
    document_ids: list[str] | None = None,
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """Hybrid retrieval: dense cosine + BM25, merged with reciprocal-rank fusion.

    Scoped to one org, ready documents only. This scans the org's chunks in Python, which is
    fine for a starter / small tenants; move the dense half to pgvector (HNSW) and the
    lexical half to Postgres full-text search before tenants reach ~100k chunks.
    """
    stmt = (
        select(Chunk, Document.title)
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Chunk.org_id == org_id, Document.org_id == org_id, Document.status == DocStatus.ready
        )
    )
    if document_ids:
        stmt = stmt.where(Chunk.document_id.in_(document_ids))
    rows = db.execute(stmt).all()
    if not rows or not query.strip():
        return []

    qvec = get_embedder().embed([query])[0]
    dense = [cosine(qvec, c.embedding) for c, _ in rows]
    lexical = _bm25_scores(tokenize(query), [tokenize(f"{t} {c.text}") for c, t in rows])

    fused = [0.0] * len(rows)
    for scores in (dense, lexical):
        order = sorted(range(len(rows)), key=lambda i: scores[i], reverse=True)
        for rank, i in enumerate(order):
            if scores[i] > 0:
                fused[i] += 1.0 / (rrf_k + rank + 1)

    best = sorted(range(len(rows)), key=lambda i: fused[i], reverse=True)[:top_k]
    return [
        RetrievedChunk(
            chunk_id=rows[i][0].id,
            document_id=rows[i][0].document_id,
            title=rows[i][1],
            ordinal=rows[i][0].ordinal,
            text=rows[i][0].text,
            score=round(fused[i], 6),
        )
        for i in best
        if fused[i] > 0
    ]
