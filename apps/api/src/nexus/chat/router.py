import json
from collections.abc import Iterator
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.audit.service import record_ctx
from nexus.auth.deps import OrgContext, get_org_context
from nexus.core.errors import AppError, NotFound
from nexus.db.models import Conversation, Message
from nexus.db.session import SessionLocal, get_db
from nexus.rag.answer import plan_answer, stream_answer

router = APIRouter(prefix="/chat", tags=["chat"])


class ConversationOut(BaseModel):
    id: str
    title: str
    created_at: datetime


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    citations: list
    created_at: datetime


class AskBody(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


def _get_conversation(db: Session, ctx: OrgContext, conversation_id: str) -> Conversation:
    conv = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.org_id == ctx.org_id,
            Conversation.user_id == ctx.user.id,  # conversations are private to their author
        )
    )
    if conv is None:
        raise NotFound("Conversation not found")
    return conv


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(
    ctx: OrgContext = Depends(get_org_context), db: Session = Depends(get_db)
) -> ConversationOut:
    conv = Conversation(org_id=ctx.org_id, user_id=ctx.user.id)
    db.add(conv)
    db.commit()
    return ConversationOut.model_validate(conv, from_attributes=True)


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(
    ctx: OrgContext = Depends(get_org_context), db: Session = Depends(get_db)
) -> list[ConversationOut]:
    rows = db.scalars(
        select(Conversation)
        .where(Conversation.org_id == ctx.org_id, Conversation.user_id == ctx.user.id)
        .order_by(Conversation.created_at.desc())
    ).all()
    return [ConversationOut.model_validate(c, from_attributes=True) for c in rows]


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(
    conversation_id: str,
    ctx: OrgContext = Depends(get_org_context),
    db: Session = Depends(get_db),
) -> list[MessageOut]:
    conv = _get_conversation(db, ctx, conversation_id)
    rows = db.scalars(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    ).all()
    return [MessageOut.model_validate(m, from_attributes=True) for m in rows]


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/conversations/{conversation_id}/messages")
def ask(
    conversation_id: str,
    body: AskBody,
    stream: bool = Query(default=True),
    ctx: OrgContext = Depends(get_org_context),
    db: Session = Depends(get_db),
):
    """Answer a question with RAG. Streams Server-Sent Events by default:
    `citations` (once), `delta` (many), then `done` or `error`."""
    conv = _get_conversation(db, ctx, conversation_id)
    history = [
        {"role": m.role, "content": m.content}
        for m in db.scalars(
            select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
        )
    ]
    plan = plan_answer(db, ctx.org_id, body.content, history)
    db.add(Message(conversation_id=conv.id, role="user", content=body.content))
    if conv.title == "New conversation":
        conv.title = body.content[:80]
    record_ctx(
        db,
        ctx,
        "chat.ask",
        target_type="conversation",
        target_id=conv.id,
        details={"sources": [c.chunk_id for c in plan.chunks]},
    )
    db.commit()
    citations = plan.citations()

    def _save(answer: str) -> str:
        # The request's session is closed by the time the stream finishes; use a fresh one.
        with SessionLocal() as s:
            msg = Message(
                conversation_id=conv.id, role="assistant", content=answer, citations=citations
            )
            s.add(msg)
            s.commit()
            return msg.id

    if not stream:
        answer = "".join(stream_answer(plan))
        return {
            "id": _save(answer),
            "content": answer,
            "citations": citations,
            "cited": plan.cited,
            "removed_citations": len(plan.removed_citations),
        }

    def events() -> Iterator[str]:
        yield _sse("citations", citations)
        parts: list[str] = []
        try:
            for delta in stream_answer(plan):
                parts.append(delta)
                yield _sse("delta", {"text": delta})
        except AppError as exc:
            yield _sse("error", {"code": exc.code, "message": exc.message})
            return
        yield _sse(
            "done",
            {
                "message_id": _save("".join(parts)),
                "cited": plan.cited,  # source numbers the answer actually uses
                "removed_citations": len(plan.removed_citations),
            },
        )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
