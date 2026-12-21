"""Golden-set evaluation for retrieval (always) and answers (optional, uses the LLM)."""

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from nexus.rag.answer import plan_answer, stream_answer
from nexus.rag.retriever import retrieve


class EvalCase(BaseModel):
    id: str
    question: str
    expected_titles: list[str] = Field(default_factory=list)
    expected_keywords: list[str] = Field(default_factory=list)


def _first_hit_rank(titles: list[str], expected: list[str]) -> int | None:
    want = {t.lower() for t in expected}
    for rank, title in enumerate(titles, start=1):
        if title.lower() in want:
            return rank
    return None


def keyword_recall(answer: str, keywords: list[str]) -> float:
    if not keywords:
        return 1.0
    low = answer.lower()
    return sum(k.lower() in low for k in keywords) / len(keywords)


def run_eval(
    db: Session, org_id: str, cases: list[EvalCase], k: int = 5, with_answers: bool = False
) -> tuple[dict, list[dict]]:
    results: list[dict] = []
    for case in cases:
        titles = [h.title for h in retrieve(db, org_id, case.question, top_k=k)]
        rank = _first_hit_rank(titles, case.expected_titles) if case.expected_titles else None
        row: dict = {
            "id": case.id,
            "retrieved": titles,
            "scored": bool(case.expected_titles),
            "hit": rank is not None,
            "reciprocal_rank": (1.0 / rank) if rank else 0.0,
        }
        if with_answers:
            answer = "".join(stream_answer(plan_answer(db, org_id, case.question)))
            row["answer"] = answer
            row["keyword_recall"] = keyword_recall(answer, case.expected_keywords)
            row["cited"] = "[" in answer
        results.append(row)

    scored = [r for r in results if r["scored"]]
    n = len(scored) or 1
    metrics = {
        "cases": len(cases),
        "k": k,
        f"hit_rate@{k}": round(sum(r["hit"] for r in scored) / n, 4),
        "mrr": round(sum(r["reciprocal_rank"] for r in scored) / n, 4),
    }
    if with_answers:
        metrics["keyword_recall"] = round(
            sum(r["keyword_recall"] for r in results) / (len(results) or 1), 4
        )
        metrics["citation_rate"] = round(sum(r["cited"] for r in results) / (len(results) or 1), 4)
    return metrics, results
