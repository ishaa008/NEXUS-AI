from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from nexus.auth.deps import OrgContext, get_org_context
from nexus.db.session import get_db
from nexus.rag.retriever import retrieve

router = APIRouter(prefix="/search", tags=["search"])


class SearchHit(BaseModel):
    chunk_id: str
    document_id: str
    title: str
    ordinal: int
    text: str
    score: float


@router.get("", response_model=list[SearchHit])
def search(
    q: str = Query(min_length=1, max_length=500),
    k: int = Query(default=10, ge=1, le=50),
    ctx: OrgContext = Depends(get_org_context),
    db: Session = Depends(get_db),
) -> list[SearchHit]:
    return [SearchHit(**hit.to_dict()) for hit in retrieve(db, ctx.org_id, q, top_k=k)]
