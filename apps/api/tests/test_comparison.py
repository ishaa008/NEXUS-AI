"""Comparison questions, under both the keyword-only (hash) and the BGE embedder.

Regression for Phase 1.5: "Compare the handbook with the Q3 report" names the documents but
no topic. Ranked against such a question every chunk scores about the same, so the report's
key finding ("7 inactive accounts") was in or out by chance, and "handbook" alone did not
count as naming the handbook.
"""

import pytest
from conftest import upload
from long_corpus import LONG_HANDBOOK, LONG_REPORT
from sqlalchemy import func, select
from test_embeddings import needs_bge
from test_rag import COMPARE, HANDBOOK, REPORT

from nexus.core.config import get_settings
from nexus.db.models import Chunk
from nexus.db.session import SessionLocal
from nexus.rag.answer import plan_answer
from nexus.rag.embeddings import get_embedder
from nexus.rag.retriever import (
    MAX_COMPARISON_CHUNKS,
    _mentioned_documents,
    retrieve_for_question,
)

TITLE_ONLY = "Compare the handbook with the Q3 report"  # the exact question from the report
FINDING = "7 inactive accounts"
TRAVEL = "\n\n".join(
    [
        "Travel Policy",
        "Book flights through the approved travel agency at least 14 days before departure.",
        "Hotels are reimbursed up to 180 USD per night in major cities.",
        "Rail is preferred over flying for trips under four hours.",
    ]
)

MODELS = ["hash", pytest.param("bge-small-en-v1.5", marks=needs_bge)]


@pytest.fixture(params=MODELS)
def docs(request, client, alice, monkeypatch):
    """The handbook, the Q3 report and an unrelated travel policy, embedded by one model."""
    monkeypatch.setattr(get_settings(), "embedding_model", request.param)
    get_embedder.cache_clear()
    assert get_embedder().model_id in ("hash-v1", request.param)  # loaded, not fallen back
    ids = {
        "handbook": upload(client, alice, "NEXUS_Demo_Employee_Handbook.md", HANDBOOK)["id"],
        "report": upload(client, alice, "NEXUS_Demo_Q3_Operations_Report.md", REPORT)["id"],
        "travel": upload(client, alice, "NEXUS_Demo_Travel_Policy.md", TRAVEL)["id"],
    }
    yield ids
    get_embedder.cache_clear()


def _retrieve(alice, question):
    with SessionLocal() as db:
        return retrieve_for_question(db, alice.org_id, question, top_k=6)


def test_title_only_comparison_retrieves_the_q3_finding(alice, docs):
    hits = _retrieve(alice, TITLE_ONLY)
    assert {h.document_id for h in hits} == {docs["handbook"], docs["report"]}
    assert any(FINDING in h.text for h in hits)
    # And it survives the evidence filter, so it reaches the answer.
    with SessionLocal() as db:
        plan = plan_answer(db, alice.org_id, TITLE_ONLY)
    assert any(FINDING in c.text for c in plan.chunks)


@pytest.fixture(params=MODELS)
def long_docs(request, client, alice, monkeypatch):
    """Long documents (several chunks each), like the real PDFs: the finding sits mid-report."""
    monkeypatch.setattr(get_settings(), "embedding_model", request.param)
    # About one section per chunk, as in the 7-chunk demo PDFs.
    monkeypatch.setattr(get_settings(), "chunk_size", 360)
    monkeypatch.setattr(get_settings(), "chunk_overlap", 40)
    get_embedder.cache_clear()
    ids = {
        "handbook": upload(client, alice, "NEXUS_Demo_Employee_Handbook.md", LONG_HANDBOOK)["id"],
        "report": upload(client, alice, "NEXUS_Demo_Q3_Operations_Report.md", LONG_REPORT)["id"],
        "travel": upload(client, alice, "NEXUS_Demo_Travel_Policy.md", TRAVEL)["id"],
    }
    yield ids
    get_embedder.cache_clear()


def test_title_only_comparison_of_long_documents_retrieves_the_q3_finding(alice, long_docs):
    with SessionLocal() as db:
        n = {
            d: db.scalar(select(func.count()).where(Chunk.document_id == long_docs[d]))
            for d in ("handbook", "report")
        }
        plan = plan_answer(db, alice.org_id, TITLE_ONLY)
        chosen = retrieve_for_question(db, alice.org_id, TITLE_ONLY, top_k=6)
    assert [c.chunk_id for c in plan.chunks] == [h.chunk_id for h in chosen]  # none cut off
    assert min(n.values()) >= 5  # long enough that a 4-chunk share could miss it
    assert {c.document_id for c in plan.chunks} == {long_docs["handbook"], long_docs["report"]}
    assert any(FINDING in c.text for c in plan.chunks)
    assert any("Multi-factor authentication" in c.text for c in plan.chunks)


def test_title_only_comparison_keeps_every_chosen_passage_as_evidence(alice, docs):
    hits = _retrieve(alice, TITLE_ONLY)
    with SessionLocal() as db:
        plan = plan_answer(db, alice.org_id, TITLE_ONLY)
    # The 0.55 similarity cut-off must not drop passages of the documents the user named.
    assert [c.chunk_id for c in plan.chunks] == [h.chunk_id for h in hits]


def test_full_title_comparison_retrieves_the_q3_finding(alice, docs):
    hits = _retrieve(alice, "Compare the Employee Handbook with the Q3 Operations Report")
    assert {h.document_id for h in hits} == {docs["handbook"], docs["report"]}
    assert any(FINDING in h.text for h in hits)


def test_title_only_comparison_gives_each_document_its_share(alice, docs):
    hits = _retrieve(alice, TITLE_ONLY)
    share = MAX_COMPARISON_CHUNKS // 2
    with SessionLocal() as db:
        for d in (docs["handbook"], docs["report"]):
            total = db.scalar(select(func.count()).where(Chunk.document_id == d))
            # A short document is included whole; a long one gets an equal share.
            assert sum(h.document_id == d for h in hits) == min(total, share)


def test_topic_comparison_still_retrieves_both_sides(alice, docs):
    hits = _retrieve(alice, COMPARE)
    assert [h.document_id for h in hits][:2] == [docs["handbook"], docs["report"]]
    texts = " ".join(h.text for h in hits)
    assert "Multi-factor authentication" in texts and FINDING in texts


@pytest.mark.parametrize(
    "question",
    [TITLE_ONLY, "Compare the Employee Handbook with the Q3 Operations Report", COMPARE],
)
def test_naming_documents_does_not_pull_in_unrelated_ones(alice, docs, question):
    assert docs["travel"] not in {h.document_id for h in _retrieve(alice, question)}


def test_one_title_word_names_a_document_only_when_comparing(alice, docs):
    with SessionLocal() as db:
        compared = [d for d, _ in _mentioned_documents(db, alice.org_id, TITLE_ONLY)]
        asked = [
            d for d, _ in _mentioned_documents(db, alice.org_id, "Does the handbook cover Q3?")
        ]
    assert compared == [docs["handbook"], docs["report"]]
    # Outside a comparison a single word is too weak a signal to treat it as naming documents.
    assert asked == []


def test_shared_title_words_do_not_name_documents(alice, docs):
    # "NEXUS" and "Demo" are in every title, so they identify none of them.
    with SessionLocal() as db:
        found = _mentioned_documents(db, alice.org_id, "Compare the NEXUS demo documents")
    assert found == []
