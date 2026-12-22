import math
import re
from collections import Counter
from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.core.config import get_settings
from nexus.db.models import Chunk, DocStatus, Document
from nexus.rag.embeddings import HASH_MODEL_ID, cosine, get_embedder, tokenize


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    title: str
    ordinal: int
    text: str
    score: float
    page: int | None = None
    # Cosine similarity to the question under the active embedder; None when the chunk was
    # embedded by a different model (not comparable) and only keyword search scored it.
    similarity: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def stem(token: str) -> str:
    """Very light normalisation for keyword matching: plurals and -ly adverbs only.

    "policies" -> "policy", "days" -> "day", "remotely" -> "remote". Deliberately cautious:
    an aggressive stemmer merges unrelated words. Applied at query time to both sides, so
    stored chunks need no re-indexing.
    """
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith("ly"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def lexical_tokens(text: str) -> list[str]:
    return [stem(t) for t in tokenize(text)]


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


def _fuse(
    dense: list[float], lexical: list[float], comparable: list[bool], rrf_k: int, semantic: bool
) -> list[float]:
    """Merge the meaning and keyword scores into one relevance score per chunk."""
    s = get_settings()
    n = len(dense)
    if s.fusion == "weighted" or (s.fusion == "auto" and semantic):
        # Min-max scale the comparable dense scores to 0..1 and BM25 by its maximum, then mix.
        comp = [dense[i] for i in range(n) if comparable[i]]
        lo, hi = (min(comp), max(comp)) if comp else (0.0, 0.0)
        top = max(lexical, default=0.0)
        return [
            s.fusion_alpha * ((dense[i] - lo) / (hi - lo) if comparable[i] and hi > lo else 0.0)
            + (1 - s.fusion_alpha) * (lexical[i] / top if top > 0 else 0.0)
            for i in range(n)
        ]
    fused = [0.0] * n
    for scores in (dense, lexical):
        order = sorted(range(n), key=lambda i: scores[i], reverse=True)
        for rank, i in enumerate(order):
            if scores[i] > 0:
                fused[i] += 1.0 / (rrf_k + rank + 1)
    return fused


def _score(
    db: Session,
    org_id: str,
    query: str,
    document_ids: list[str] | None = None,
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """All matching chunks, best first. Scoped to one org, ready documents only."""
    stmt = (
        select(Chunk, Document.title)
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Chunk.org_id == org_id, Document.org_id == org_id, Document.status == DocStatus.ready
        )
    )
    if document_ids:
        stmt = stmt.where(Chunk.document_id.in_(document_ids))
    # A fixed order makes ties (common with keyword-only scoring) break the same way every
    # run; without it the database returns rows in an arbitrary order and evals drift.
    rows = db.execute(stmt.order_by(Document.title, Document.id, Chunk.ordinal)).all()
    if not rows or not query.strip():
        return []

    embedder = get_embedder()
    qvec = embedder.embed_query(query)
    # Only vectors made by the same model are comparable. Others (e.g. not yet re-embedded
    # after a model change) are left to keyword search until `nexus.rag.reembed` updates them.
    sims: list[float | None] = [
        cosine(qvec, c.embedding)
        if (c.embedding_model or HASH_MODEL_ID) == embedder.model_id
        and len(c.embedding) == len(qvec)
        else None
        for c, _ in rows
    ]
    dense = [x if x is not None else 0.0 for x in sims]
    lexical = _bm25_scores(
        lexical_tokens(query), [lexical_tokens(f"{t} {c.text}") for c, t in rows]
    )

    fused = _fuse(dense, lexical, [x is not None for x in sims], rrf_k, embedder.semantic)
    best = sorted(range(len(rows)), key=lambda i: fused[i], reverse=True)
    return [
        RetrievedChunk(
            chunk_id=rows[i][0].id,
            document_id=rows[i][0].document_id,
            title=rows[i][1],
            ordinal=rows[i][0].ordinal,
            text=rows[i][0].text,
            score=round(fused[i], 6),
            page=rows[i][0].page,
            similarity=None if sims[i] is None else round(sims[i], 4),
        )
        for i in best
        if fused[i] > 0
    ]


def retrieve(
    db: Session,
    org_id: str,
    query: str,
    top_k: int = 6,
    document_ids: list[str] | None = None,
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """Hybrid retrieval: dense cosine + BM25, merged with reciprocal-rank fusion.

    This scans the org's chunks in Python, which is fine for a starter / small tenants; move
    the dense half to pgvector (HNSW) and the lexical half to Postgres full-text search
    before tenants reach ~100k chunks.
    """
    return _score(db, org_id, query, document_ids, rrf_k)[:top_k]


# --- Multi-document questions -------------------------------------------------------------

_COMPARE = re.compile(
    r"\b(compare[ds]?|comparing|comparison|versus|vs|differ(s|ence|ences|ent)?|contrast(s|ed|ing)?)\b",
    re.IGNORECASE,
)
# Title words that never identify a document.
_GENERIC_TITLE_TOKENS = frozenset("pdf md txt html htm markdown doc docx final draft v1 v2".split())
_COMPARE_WORDS = frozenset(
    "compare compared compares comparing comparison versus vs differ differs difference "
    "differences different contrast contrasts contrasted contrasting".split()
)
MAX_COMPARED_DOCS = 4
MAX_COMPARISON_CHUNKS = 16


def _per_doc_k(top_k: int) -> int:
    # Each compared document gets its own share rather than splitting top_k: a section's
    # follow-on chunks often lack its heading words and rank just below the first few.
    return max(4, top_k // 2 + 1)


def _shares_content(chunk: RetrievedChunk, content_tokens: set[str]) -> bool:
    """True when the chunk's text (not its title) contains enough of the question's words."""
    overlap = content_tokens.intersection(tokenize(chunk.text))
    return len(overlap) >= min(2, len(content_tokens))


def _mentioned_documents(db: Session, org_id: str, query: str) -> list[tuple[str, frozenset[str]]]:
    """Documents the question names by title, in the order it names them.

    A document counts as named when the question contains at least two of its distinctive
    title words (all of them, if it has only one). Words shared by every title in the org
    (a common prefix like "Acme_" or "NEXUS_Demo_") are not distinctive. In a comparison
    ("compare the handbook with the Q3 report") one word is enough when it appears in no other
    document's title: people shorten titles when they set two documents side by side.
    """
    docs = db.execute(
        select(Document.id, Document.title).where(
            Document.org_id == org_id, Document.status == DocStatus.ready
        )
    ).all()
    if len(docs) < 2:
        return []
    title_tokens = {doc_id: set(tokenize(title)) - _GENERIC_TITLE_TOKENS for doc_id, title in docs}
    shared = set.intersection(*title_tokens.values())
    query_tokens = tokenize(query)
    comparing = bool(_COMPARE.search(query))
    found: list[tuple[int, str, frozenset[str]]] = []
    for doc_id, toks in title_tokens.items():
        distinctive = toks - shared
        hits = distinctive.intersection(query_tokens)
        elsewhere = set().union(*(t for d, t in title_tokens.items() if d != doc_id))
        if distinctive and (
            len(hits) >= min(2, len(distinctive)) or (comparing and hits - elsewhere)
        ):
            first = min(query_tokens.index(t) for t in hits)
            found.append((first, doc_id, frozenset(distinctive)))
    return [(doc_id, toks) for _, doc_id, toks in sorted(found)]


def _whole_document_rankings(
    db: Session, org_id: str, doc_ids: list[str]
) -> list[list[RetrievedChunk]]:
    """Rank each document's chunks for a comparison that names documents but no topic.

    The question ("compare the handbook with the Q3 report") has no topic to score against:
    every chunk is about equally similar to it, so ranking on it picks near-random passages.
    Instead each chunk is ranked by how closely it matches some passage of the other
    documents (same embedding model only), which puts the subjects both documents address
    first. Chunks without a comparable vector follow in reading order.
    """
    rows = db.execute(
        select(Chunk, Document.title)
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Chunk.org_id == org_id,
            Document.org_id == org_id,
            Document.status == DocStatus.ready,
            Chunk.document_id.in_(doc_ids),
        )
        .order_by(Chunk.ordinal)
    ).all()
    model_id = get_embedder().model_id
    usable = [(c, t) for c, t in rows if (c.embedding_model or HASH_MODEL_ID) == model_id]
    out = []
    for doc_id in doc_ids:
        others = [c.embedding for c, _ in usable if c.document_id != doc_id]
        scored = []
        for c, title in rows:
            if c.document_id != doc_id:
                continue
            comparable = (c, title) in usable and others
            align = max(cosine(c.embedding, o) for o in others) if comparable else None
            scored.append(
                RetrievedChunk(
                    chunk_id=c.id,
                    document_id=c.document_id,
                    title=title,
                    ordinal=c.ordinal,
                    text=c.text,
                    score=round(align, 6) if align is not None else 0.0,
                    page=c.page,
                    similarity=None,  # not a similarity to the question
                )
            )
        scored.sort(key=lambda h: (-h.score, h.ordinal))
        out.append(scored)
    return out


def _interleave(ranked: list[list[RetrievedChunk]], per_doc: int) -> list[RetrievedChunk]:
    """Round-robin over the documents' rankings: best of each, then second of each, ..."""
    out: list[RetrievedChunk] = []
    for depth in range(per_doc):
        out += [chunks[depth] for chunks in ranked if depth < len(chunks)]
    return out[:MAX_COMPARISON_CHUNKS]


MAX_ASPECT_CHUNKS = 3
MAX_OTHER_DOC_CHUNKS = 2
COMMON_TERM_SHARE = 0.5  # a word in more than half the chunks says little about the topic


def _aspects(question: str, pool: list[RetrievedChunk]) -> list[str]:
    """The question's topic words, normalised, in question order: words that appear in some
    chunk but not in most of them."""
    chunk_words = [set(lexical_tokens(f"{c.title} {c.text}")) for c in pool]
    if not chunk_words:
        return []
    seen: list[str] = []
    for word in lexical_tokens(question):
        if word in seen or word in _COMPARE_WORDS:
            continue
        df = sum(word in words for words in chunk_words)
        if 0 < df <= COMMON_TERM_SHARE * len(chunk_words):
            seen.append(word)
    return seen


def _cover_aspects(
    chosen: list[RetrievedChunk], pool: list[RetrievedChunk], question: str
) -> list[RetrievedChunk]:
    """Add the best chunk for each topic of the question that no chosen chunk mentions yet.

    "Can I work remotely while on medical leave?" has two topics; a top-k filled with remote
    work passages would otherwise never show the leave rules.
    """
    covered = (
        set().union(*(lexical_tokens(f"{c.title} {c.text}") for c in chosen)) if chosen else set()
    )
    ids = {c.chunk_id for c in chosen}
    out = list(chosen)
    for word in _aspects(question, pool):
        if word in covered or len(out) - len(chosen) >= MAX_ASPECT_CHUNKS:
            continue
        best = next(
            (
                c
                for c in pool
                if c.chunk_id not in ids and word in lexical_tokens(f"{c.title} {c.text}")
            ),
            None,
        )
        if best is not None:
            out.append(best)
            ids.add(best.chunk_id)
            covered |= set(lexical_tokens(f"{best.title} {best.text}"))
    return out


def retrieve_for_question(
    db: Session, org_id: str, question: str, top_k: int = 6
) -> list[RetrievedChunk]:
    """Retrieval for chat answers: plain hybrid ranking, plus per-document coverage when the
    question spans several documents.

    A global top-k lets one document crowd out the others (its title words alone can win
    every slot), so a comparison would only ever see one side. When the question names two
    or more documents, or asks to compare and several documents match, each document is
    ranked on its own and the results are interleaved so every side gets its own share
    (`_per_doc_k`), so comparisons may return more than top_k chunks.
    """
    mentioned = _mentioned_documents(db, org_id, question)
    if len(mentioned) >= 2:
        # Rank inside each named document on the content words: the title words only say
        # which document is meant, and would otherwise make every chunk look equally relevant.
        title_words = set().union(*(toks for _, toks in mentioned))
        content = [t for t in tokenize(question) if t not in title_words | _COMPARE_WORDS]
        doc_ids = [doc_id for doc_id, _ in mentioned[:MAX_COMPARED_DOCS]]
        if content:
            ranked = []
            for doc_id in doc_ids:
                hits = _score(db, org_id, " ".join(content), [doc_id])
                # No chunk matches the topic: rank the document on the whole question.
                ranked.append(hits or _score(db, org_id, question, [doc_id]))
            per_doc = _per_doc_k(top_k)
        else:
            # No topic beyond the titles: the question is about the documents as a whole,
            # so each gets an equal share of the comparison budget (all of a short one).
            ranked = _whole_document_rankings(db, org_id, doc_ids)
            per_doc = max(_per_doc_k(top_k), MAX_COMPARISON_CHUNKS // len(doc_ids))
        chosen = _interleave([r for r in ranked if r], per_doc)
        # Other documents can qualify or contradict the named ones ("the handbook says
        # no work of any kind during medical leave"), so offer the best of them too.
        named = {doc_id for doc_id, _ in mentioned}
        pool = _score(db, org_id, question)
        content_set = set(content)
        # Only a shared topic qualifies another document; naming documents is not a reason
        # to add unrelated ones (with no topic words every chunk would "share" them).
        others = (
            [h for h in pool if h.document_id not in named and _shares_content(h, content_set)][
                :MAX_OTHER_DOC_CHUNKS
            ]
            if content_set
            else []
        )
        return _cover_aspects(chosen + others, pool, question)

    hits = _score(db, org_id, question)
    if _COMPARE.search(question):
        content_tokens = set(tokenize(question)) - _COMPARE_WORDS
        per_doc: dict[str, list[RetrievedChunk]] = {}
        relevant: list[str] = []
        for h in hits:  # already best-first, so documents come in order of their best chunk
            per_doc.setdefault(h.document_id, []).append(h)
            if h.document_id not in relevant and _shares_content(h, content_tokens):
                relevant.append(h.document_id)
        if len(relevant) >= 2:
            ranked = [per_doc[d] for d in relevant[:MAX_COMPARED_DOCS]]
            return _cover_aspects(_interleave(ranked, _per_doc_k(top_k)), hits, question)
    return _cover_aspects(hits[:top_k], hits, question)
