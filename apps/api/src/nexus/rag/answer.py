import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from nexus.core.config import get_settings
from nexus.core.logging import get_logger
from nexus.rag import llm
from nexus.rag.citations import CitationFilter, filter_citations
from nexus.rag.embeddings import get_embedder, tokenize
from nexus.rag.prompt import build_system, build_user_turn
from nexus.rag.retriever import RetrievedChunk, retrieve_for_question
from nexus.settings.service import get_org_settings

log = get_logger(__name__)

HISTORY_TURNS = 6

# A follow-up leans on the previous question for its topic: "what about contractors?",
# "does that apply to them?", "and in Germany?".
_FOLLOW_UP = re.compile(
    r"^\s*(and|but|also|so|then|or|what about|how about|why|why not|same)\b"
    r"|\b(it|its|that|this|those|these|they|them|their|there|same|above|previous|former|latter)\b",
    re.IGNORECASE,
)
FOLLOW_UP_MAX_WORDS = 3


def is_follow_up(question: str) -> bool:
    return bool(_FOLLOW_UP.search(question)) or len(tokenize(question)) <= FOLLOW_UP_MAX_WORDS


def retrieval_query(question: str, history: list[dict] | None) -> str:
    """The text to retrieve on: the question, plus the previous question for a follow-up.

    The model sees the whole conversation, but retrieval only sees this string, so a
    follow-up like "how many days per week?" must carry its topic along.
    """
    previous = next(
        (m["content"] for m in reversed(history or []) if m.get("role") == "user"), None
    )
    if previous and is_follow_up(question):
        return f"{previous}\n{question}"
    return question


@dataclass
class AnswerPlan:
    question: str
    chunks: list[RetrievedChunk]
    system: str
    messages: list[dict] = field(default_factory=list)
    query: str = ""  # what retrieval ran on (question + context for follow-ups)
    cited: list[int] = field(default_factory=list)  # filled in while the answer streams
    removed_citations: list[int] = field(default_factory=list)

    def citations(self) -> list[dict]:
        return [
            {
                "index": i,
                "document_id": c.document_id,
                "title": c.title,
                "chunk_id": c.chunk_id,
                "chunk": c.ordinal,
                "page": c.page,
                "snippet": c.text[:240],
            }
            for i, c in enumerate(self.chunks, start=1)
        ]


def _with_evidence(chunks: list[RetrievedChunk], question: str) -> list[RetrievedChunk]:
    """Keep only chunks that plausibly bear on the question.

    A chunk counts as evidence when it shares a word with the question, or, with a semantic
    embedder, when its similarity reaches `semantic_evidence_threshold` (so "sign-in
    protection" can find a passage about MFA). With the hash embedder a chunk with no shared
    word only matches by hash collision. Keeping noise would invite a made-up answer.

    The word check includes the chunk's title on purpose: in "compare the handbook with the
    Q3 report" many chosen passages score below the threshold (0.48 to 0.55 on the demo
    PDFs) and share no word with the question in their text, but every passage of a named
    document carries the title words the question used to name it. Do not drop the title.
    """
    words = set(tokenize(question))
    if not words:
        return chunks
    threshold = get_settings().semantic_evidence_threshold if get_embedder().semantic else None
    return [
        c
        for c in chunks
        if words.intersection(tokenize(f"{c.title} {c.text}"))
        or (threshold is not None and c.similarity is not None and c.similarity >= threshold)
    ]


def plan_answer(
    db: Session, org_id: str, question: str, history: list[dict] | None = None
) -> AnswerPlan:
    org = get_org_settings(db, org_id)
    top_k = org.retrieval_top_k or get_settings().retrieval_top_k
    query = retrieval_query(question, history)
    chunks = _with_evidence(retrieve_for_question(db, org_id, query, top_k=top_k), query)
    messages = list((history or [])[-HISTORY_TURNS * 2 :])
    messages.append({"role": "user", "content": build_user_turn(question, chunks)})
    return AnswerPlan(
        question, chunks, build_system(org.system_instructions), messages, query=query
    )


def _best_sentence(text: str, query_tokens: set[str]) -> tuple[int, str]:
    best: tuple[int, str] = (0, "")
    for line in text.splitlines():
        line = line.strip().lstrip("-*• ").strip()
        if not line or line.startswith("#"):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            overlap = len(query_tokens & set(tokenize(sentence)))
            if overlap > best[0]:
                best = (overlap, sentence)
    return best


def extractive_answer(
    plan: AnswerPlan,
    header: str = "Here is what your documents say (LLM disabled, showing extracts):",
) -> str:
    """No-LLM fallback: quote the sentence that best matches the question in each top source."""
    query_tokens = set(tokenize(plan.query or plan.question))
    picks = [
        (i, sentence)
        for i, c in enumerate(plan.chunks[:3], start=1)
        for score, sentence in [_best_sentence(c.text, query_tokens)]
        if score > 0
    ]
    if not picks:
        return "I couldn't find anything about that in your documents."
    lines = [header]
    lines += [f"- {sentence[:300]} [{i}]" for i, sentence in picks]
    return "\n".join(lines)


NO_EVIDENCE = (
    "I couldn't find anything about that in your documents, so I can't answer it from them. "
    "Try rephrasing, or upload a document that covers it."
)


def stream_answer(plan: AnswerPlan) -> Iterator[str]:
    """Yield the answer text, with citation numbers that match no source removed.

    Records which sources were cited (`plan.cited`) and which numbers were removed
    (`plan.removed_citations`) once the stream ends.
    """
    f = CitationFilter(len(plan.chunks))
    try:
        yield from filter_citations(_answer_text(plan), f)
    finally:
        plan.cited = sorted(f.cited)
        plan.removed_citations = f.removed
        if f.removed:
            log.warning(
                "removed citations that match no source",
                extra={"data": {"removed": f.removed, "sources": len(plan.chunks)}},
            )


def _answer_text(plan: AnswerPlan) -> Iterator[str]:
    """Yield the answer text.

    With no retrieved sources there is nothing to ground an answer in, so say so without
    calling the model. If Claude is off or fails before writing anything, fall back to quoting
    the sources, with a notice saying why. A failure part-way through re-raises, so the
    caller can report it rather than store a half answer.
    """
    if not plan.chunks:
        yield NO_EVIDENCE
        return
    if not get_settings().llm_enabled:
        yield extractive_answer(plan)
        return
    started = False
    try:
        for delta in llm.stream_text(plan.system, plan.messages):
            started = True
            yield delta
    except llm.LLMUnavailable as exc:
        if started:
            raise
        yield extractive_answer(
            plan,
            f"AI answer unavailable: {exc.reason}. "
            "Here is what your documents say (showing extracts):",
        )
