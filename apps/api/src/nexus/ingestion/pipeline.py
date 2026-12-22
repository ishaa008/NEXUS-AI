from sqlalchemy import delete
from sqlalchemy.orm import Session

from nexus.core.config import get_settings
from nexus.core.logging import get_logger
from nexus.db.models import Chunk, DocStatus, Document
from nexus.db.session import SessionLocal
from nexus.ingestion.chunker import chunk_text
from nexus.ingestion.parsers import extract_pages
from nexus.rag.embeddings import get_embedder

log = get_logger(__name__)


def ingest(db: Session, doc: Document, data: bytes) -> Document:
    """Parse -> chunk -> embed -> store. Idempotent: re-running replaces the doc's chunks."""
    s = get_settings()
    doc.status = DocStatus.processing
    db.commit()
    try:
        pages = extract_pages(data, doc.mime_type)
        if not pages:
            raise ValueError("No extractable text")
        # Chunk page by page so every chunk can be cited with its page number.
        pieces = [
            (page, piece)
            for page, text in pages
            for piece in chunk_text(text, s.chunk_size, s.chunk_overlap)
        ]
        embedder = get_embedder()
        vectors = embedder.embed([f"{doc.title}\n{p}" for _, p in pieces])
        db.execute(delete(Chunk).where(Chunk.document_id == doc.id))
        db.add_all(
            Chunk(
                org_id=doc.org_id,
                document_id=doc.id,
                ordinal=i,
                page=page,
                text=piece,
                embedding=v,
                embedding_model=embedder.model_id,
            )
            for i, ((page, piece), v) in enumerate(zip(pieces, vectors, strict=True))
        )
        doc.chunk_count = len(pieces)
        doc.status = DocStatus.ready
        doc.error = None
    except Exception as exc:  # record the failure on the document, don't crash the worker
        db.rollback()
        log.exception("ingestion failed", extra={"data": {"document_id": doc.id}})
        doc.status = DocStatus.failed
        doc.error = str(exc)[:500]
    db.commit()
    return doc


def ingest_in_background(document_id: str, data: bytes) -> None:
    """Entry point for FastAPI BackgroundTasks (own session). Swap for a queue worker at scale."""
    with SessionLocal() as db:
        doc = db.get(Document, document_id)
        if doc is not None:
            ingest(db, doc, data)
