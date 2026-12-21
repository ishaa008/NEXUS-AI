import hashlib
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.audit.service import record_ctx
from nexus.auth.deps import OrgContext, get_org_context, require_role
from nexus.core.config import get_settings
from nexus.core.errors import AppError, Conflict, NotFound
from nexus.db.models import Chunk, DocStatus, Document, Role
from nexus.db.session import get_db
from nexus.ingestion.parsers import detect_mime
from nexus.ingestion.pipeline import ingest_in_background

router = APIRouter(prefix="/documents", tags=["documents"])


class DocumentOut(BaseModel):
    id: str
    title: str
    mime_type: str
    size_bytes: int
    status: str
    error: str | None
    chunk_count: int
    created_at: datetime


class ChunkOut(BaseModel):
    id: str
    ordinal: int
    text: str


def _get_doc(db: Session, ctx: OrgContext, document_id: str) -> Document:
    doc = db.scalar(
        select(Document).where(Document.id == document_id, Document.org_id == ctx.org_id)
    )
    if doc is None:
        raise NotFound("Document not found")
    return doc


@router.post("", response_model=DocumentOut, status_code=202)
async def upload(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    ctx: OrgContext = Depends(require_role(Role.member)),
    db: Session = Depends(get_db),
) -> DocumentOut:
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise AppError("File too large", code="too_large", status_code=413)
    if not data:
        raise AppError("Empty file", code="empty_file")
    filename = file.filename or "untitled"
    mime = detect_mime(filename, file.content_type)
    digest = hashlib.sha256(data).hexdigest()
    existing = db.scalar(
        select(Document).where(Document.org_id == ctx.org_id, Document.content_hash == digest)
    )
    if existing is not None:
        if existing.status != DocStatus.failed:
            raise Conflict("This file was already uploaded")
        # A failed copy holds no chunks: replace it so the file can be retried.
        db.delete(existing)
        db.flush()

    doc = Document(
        org_id=ctx.org_id,
        title=filename[:500],
        mime_type=mime,
        size_bytes=len(data),
        content_hash=digest,
        created_by=ctx.user.id,
    )
    db.add(doc)
    db.flush()
    record_ctx(
        db,
        ctx,
        "document.upload",
        target_type="document",
        target_id=doc.id,
        details={"title": doc.title, "size": len(data)},
    )
    db.commit()
    background.add_task(ingest_in_background, doc.id, data)
    return DocumentOut.model_validate(doc, from_attributes=True)


@router.get("", response_model=list[DocumentOut])
def list_documents(
    ctx: OrgContext = Depends(get_org_context), db: Session = Depends(get_db)
) -> list[DocumentOut]:
    rows = db.scalars(
        select(Document).where(Document.org_id == ctx.org_id).order_by(Document.created_at.desc())
    ).all()
    return [DocumentOut.model_validate(d, from_attributes=True) for d in rows]


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: str, ctx: OrgContext = Depends(get_org_context), db: Session = Depends(get_db)
) -> DocumentOut:
    return DocumentOut.model_validate(_get_doc(db, ctx, document_id), from_attributes=True)


@router.get("/{document_id}/chunks", response_model=list[ChunkOut])
def get_chunks(
    document_id: str, ctx: OrgContext = Depends(get_org_context), db: Session = Depends(get_db)
) -> list[ChunkOut]:
    doc = _get_doc(db, ctx, document_id)
    rows = db.scalars(
        select(Chunk)
        .where(Chunk.document_id == doc.id, Chunk.org_id == ctx.org_id)
        .order_by(Chunk.ordinal)
    ).all()
    return [ChunkOut(id=c.id, ordinal=c.ordinal, text=c.text) for c in rows]


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: str,
    ctx: OrgContext = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
) -> None:
    doc = _get_doc(db, ctx, document_id)
    record_ctx(
        db,
        ctx,
        "document.delete",
        target_type="document",
        target_id=doc.id,
        details={"title": doc.title},
    )
    db.delete(doc)
    db.commit()
