"""Embeddings: model versioning, loading and fallback, re-embedding, semantic retrieval.

Tests marked `needs_bge` use the real BAAI bge-small-en-v1.5 model and run only when it is
already in the local cache (they never download it). CI downloads it in a cached step.
"""

import math
from pathlib import Path

import pytest
from conftest import upload
from sqlalchemy import select

from nexus.core.config import get_settings
from nexus.db.models import Chunk
from nexus.db.session import SessionLocal
from nexus.rag import embeddings, reembed
from nexus.rag.answer import plan_answer
from nexus.rag.embeddings import (
    BGEEmbedder,
    EmbedderUnavailable,
    HashEmbedder,
    embedder_status,
    get_embedder,
)
from nexus.rag.retriever import retrieve


def _bge_cached() -> bool:
    try:
        BGEEmbedder(get_settings().embedding_cache_dir, allow_download=False)
    except EmbedderUnavailable:
        return False
    return True


needs_bge = pytest.mark.skipif(not _bge_cached(), reason="BGE model not in the local cache")


@pytest.fixture
def use_model(monkeypatch):
    """Switch the configured embedding model for one test."""

    def switch(name: str, **settings):
        s = get_settings()
        monkeypatch.setattr(s, "embedding_model", name)
        for k, v in settings.items():
            monkeypatch.setattr(s, k, v)
        get_embedder.cache_clear()
        return get_embedder()

    yield switch
    get_embedder.cache_clear()


class TagEmbedder(HashEmbedder):
    """The hash embedder under another model id: stands in for "a newer model"."""

    model_id = "test-v2"


def _chunks(doc_id: str) -> list[Chunk]:
    with SessionLocal() as db:
        return db.scalars(
            select(Chunk).where(Chunk.document_id == doc_id).order_by(Chunk.ordinal)
        ).all()


# --- Versioning -----------------------------------------------------------------------------


def test_ingestion_records_the_model_that_made_each_vector(client, alice):
    doc = upload(client, alice, "a.md", "Remote work is allowed three days a week.")
    chunks = _chunks(doc["id"])
    assert chunks and {c.embedding_model for c in chunks} == {"hash-v1"}
    assert all(len(c.embedding) == 384 for c in chunks)


def test_vectors_from_another_model_are_never_compared(client, alice, monkeypatch):
    doc = upload(client, alice, "a.md", "Remote work is allowed three days a week.")
    monkeypatch.setattr(embeddings, "get_embedder", lambda: TagEmbedder())
    monkeypatch.setattr("nexus.rag.retriever.get_embedder", lambda: TagEmbedder())
    with SessionLocal() as db:
        hits = retrieve(db, alice.org_id, "remote work days")
    # Still found by keyword search, but no cross-model similarity was computed.
    assert hits[0].document_id == doc["id"] and hits[0].similarity is None


# --- Loading and failure handling -------------------------------------------------------------


def test_missing_model_with_downloads_off_falls_back_to_hash(use_model, tmp_path):
    active = use_model(
        "bge-small-en-v1.5", embedding_cache_dir=str(tmp_path), embedding_allow_download=False
    )
    assert active.model_id == "hash-v1"
    assert embedder_status() == {
        "configured": "bge-small-en-v1.5",
        "active": "hash-v1",
        "degraded": True,
    }


def test_failed_download_falls_back_and_search_still_works(
    client, alice, use_model, tmp_path, monkeypatch
):
    def broken(*a, **kw):
        raise OSError("network unreachable")

    monkeypatch.setattr("fastembed.TextEmbedding", broken)
    assert use_model("bge-small-en-v1.5", embedding_cache_dir=str(tmp_path)).model_id == "hash-v1"
    upload(client, alice, "a.md", "Remote work is allowed three days a week.")
    hits = client.get("/api/v1/search", params={"q": "remote work"}, headers=alice.headers)
    assert hits.status_code == 200 and hits.json()[0]["title"] == "a.md"
    assert client.get("/readyz").json()["embeddings"]["degraded"] is True


def test_unknown_model_name_falls_back(use_model):
    assert use_model("not-a-model").model_id == "hash-v1"


def test_reembed_refuses_while_degraded(use_model, tmp_path):
    use_model(
        "bge-small-en-v1.5", embedding_cache_dir=str(tmp_path), embedding_allow_download=False
    )
    with pytest.raises(RuntimeError, match="not loaded"):
        reembed.reembed()


# --- Re-embedding -----------------------------------------------------------------------------


def test_reembed_updates_only_stale_chunks_and_is_resumable(client, alice, monkeypatch):
    a = upload(client, alice, "a.md", "Remote work is allowed three days a week.")
    b = upload(client, alice, "b.md", "Medical leave lasts up to twelve weeks.")
    before = {c.id: (c.text, c.ordinal, c.page) for d in (a, b) for c in _chunks(d["id"])}

    monkeypatch.setattr(reembed, "get_embedder", lambda: TagEmbedder())
    monkeypatch.setattr(reembed, "embedder_status", lambda: {"degraded": False})
    dry = reembed.reembed(dry_run=True)
    assert (dry.stale_before, dry.updated) == (len(before), 0)
    assert {c.embedding_model for d in (a, b) for c in _chunks(d["id"])} == {"hash-v1"}

    done = reembed.reembed(batch_size=1)  # one commit per chunk
    assert done.updated == len(before)
    after = {c.id: (c.text, c.ordinal, c.page) for d in (a, b) for c in _chunks(d["id"])}
    assert after == before  # ids, text, order and pages untouched: citations stay valid
    assert {c.embedding_model for d in (a, b) for c in _chunks(d["id"])} == {"test-v2"}
    assert reembed.reembed().updated == 0  # nothing left to do


def test_reembed_can_be_limited_to_one_org(client, alice, bob, monkeypatch):
    upload(client, alice, "a.md", "Remote work is allowed three days a week.")
    theirs = upload(client, bob, "b.md", "Medical leave lasts up to twelve weeks.")
    monkeypatch.setattr(reembed, "get_embedder", lambda: TagEmbedder())
    monkeypatch.setattr(reembed, "embedder_status", lambda: {"degraded": False})
    reembed.reembed(org_id=alice.org_id)
    assert {c.embedding_model for c in _chunks(theirs["id"])} == {"hash-v1"}


# --- The real BGE model -----------------------------------------------------------------------


@needs_bge
def test_bge_vectors_are_384_dim_and_normalised():
    m = BGEEmbedder(get_settings().embedding_cache_dir, allow_download=False)
    v = m.embed(["hello world"])[0]
    assert len(v) == 384 and math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-3)
    assert Path(get_settings().embedding_cache_dir).expanduser().is_dir()


@needs_bge
def test_bge_similarity_follows_meaning_not_shared_words():
    m = BGEEmbedder(get_settings().embedding_cache_dir, allow_download=False)
    q = m.embed_query("What sign-in protection do staff need?")
    mfa, leave = m.embed(
        [
            "Multi-factor authentication is required for email and source control.",
            "Employees receive 25 days of annual leave per year.",
        ]
    )
    sim = lambda a, b: sum(x * y for x, y in zip(a, b, strict=True))  # noqa: E731
    assert sim(q, mfa) > sim(q, leave) + 0.1


@needs_bge
def test_paraphrased_question_finds_the_passage_only_with_bge(client, alice, use_model):
    docs = {
        "security.md": "Multi-factor authentication is mandatory for every company account.",
        "leave.md": "Staff receive 25 days of annual leave each year.",
        "travel.md": "Book flights through the approved travel agency.",
    }
    q = "What sign-in protection do staff need?"

    use_model("hash")
    for name, text in docs.items():
        upload(client, alice, name, text)
    with SessionLocal() as db:
        hash_plan = plan_answer(db, alice.org_id, q)
    # Keyword-only evidence: "staff" points at the leave policy, MFA is never found.
    assert "security.md" not in [c.title for c in hash_plan.chunks]

    use_model("bge-small-en-v1.5")
    monkeypatch_reembed = reembed.reembed()
    assert monkeypatch_reembed.updated == 3
    with SessionLocal() as db:
        bge_plan = plan_answer(db, alice.org_id, q)
    assert bge_plan.chunks[0].title == "security.md"
    assert bge_plan.chunks[0].similarity >= get_settings().semantic_evidence_threshold


@needs_bge
def test_unrelated_question_still_has_no_evidence_with_bge(client, alice, use_model):
    use_model("bge-small-en-v1.5")
    upload(client, alice, "security.md", "Multi-factor authentication is mandatory.")
    upload(client, alice, "leave.md", "Staff receive 25 days of annual leave each year.")
    with SessionLocal() as db:
        plan = plan_answer(db, alice.org_id, "What is the capital of Mongolia?")
    assert plan.chunks == []
