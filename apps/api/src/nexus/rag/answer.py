import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from nexus.core.config import get_settings
from nexus.rag import llm
from nexus.rag.embeddings import tokenize
from nexus.rag.prompt import build_system, build_user_turn
from nexus.rag.retriever import RetrievedChunk, retrieve_for_question
from nexus.settings.service import get_org_settings

HISTORY_TURNS = 6


@dataclass
class AnswerPlan:
    question: str
    chunks: list[RetrievedChunk]
    system: str
    messages: list[dict] = field(default_factory=list)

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
    """Drop chunks that share no word with the question.

    The default embedder hashes words, so a chunk with no word in common with the question
    only matches by hash collision: it is noise, not evidence. Keeping it would hand the
    model unrelated text and invite a made-up answer.
    """
    words = set(tokenize(question))
    if not words:
        return chunks
    return [c for c in chunks if words.intersection(tokenize(f"{c.title} {c.text}"))]


def plan_answer(
    db: Session, org_id: str, question: str, history: list[dict] | None = None
) -> AnswerPlan:
    org = get_org_settings(db, org_id)
    top_k = org.retrieval_top_k or get_settings().retrieval_top_k
    chunks = _with_evidence(retrieve_for_question(db, org_id, question, top_k=top_k), question)
    messages = list((history or [])[-HISTORY_TURNS * 2 :])
    messages.append({"role": "user", "content": build_user_turn(question, chunks)})
    return AnswerPlan(question, chunks, build_system(org.system_instructions), messages)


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
    query_tokens = set(tokenize(plan.question))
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
