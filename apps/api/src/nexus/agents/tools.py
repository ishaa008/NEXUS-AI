"""Tools the research agent may call. Every tool is scoped to the caller's org."""

import json
from collections.abc import Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.db.models import Chunk, DocStatus, Document
from nexus.rag.retriever import retrieve

TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "search_documents",
        "description": "Hybrid keyword + semantic search over the organization's documents. "
        "Returns the best-matching passages with their document ids.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to look for."},
                "k": {"type": "integer", "description": "Number of passages (1-10)."},
            },
            "required": ["query", "k"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_documents",
        "description": "List the titles and ids of all ready documents in the organization.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_document",
        "description": "Read consecutive chunks of one document, starting at `start`.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string"},
                "start": {"type": "integer", "description": "First chunk ordinal (0-based)."},
                "count": {"type": "integer", "description": "How many chunks (1-8)."},
            },
            "required": ["document_id", "start", "count"],
            "additionalProperties": False,
        },
    },
]


class ToolError(Exception):
    pass


def _search(db: Session, org_id: str, query: str, k: int) -> list[dict]:
    hits = retrieve(db, org_id, query, top_k=max(1, min(k, 10)))
    return [
        {"document_id": h.document_id, "title": h.title, "chunk": h.ordinal, "text": h.text}
        for h in hits
    ]


def _list(db: Session, org_id: str) -> list[dict]:
    rows = db.scalars(
        select(Document).where(Document.org_id == org_id, Document.status == DocStatus.ready)
    ).all()
    return [{"document_id": d.id, "title": d.title, "chunks": d.chunk_count} for d in rows]


def _read(db: Session, org_id: str, document_id: str, start: int, count: int) -> list[dict]:
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.org_id == org_id))
    if doc is None:
        raise ToolError("No such document in this organization")
    rows = db.scalars(
        select(Chunk)
        .where(Chunk.document_id == doc.id, Chunk.org_id == org_id, Chunk.ordinal >= max(0, start))
        .order_by(Chunk.ordinal)
        .limit(max(1, min(count, 8)))
    ).all()
    return [{"chunk": c.ordinal, "text": c.text} for c in rows]


def make_executor(db: Session, org_id: str) -> Callable[[str, dict], str]:
    handlers: dict[str, Callable[..., Any]] = {
        "search_documents": lambda query, k: _search(db, org_id, query, k),
        "list_documents": lambda: _list(db, org_id),
        "read_document": lambda document_id, start, count: _read(
            db, org_id, document_id, start, count
        ),
    }

    def execute(name: str, args: dict) -> str:
        handler = handlers.get(name)
        if handler is None:
            raise ToolError(f"Unknown tool {name}")
        try:
            return json.dumps(handler(**args))
        except TypeError as exc:
            raise ToolError(f"Bad arguments: {exc}") from exc

    return execute
