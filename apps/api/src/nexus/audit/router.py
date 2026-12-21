from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.auth.deps import OrgContext, require_role
from nexus.db.models import AuditEvent, Role
from nexus.db.session import get_db

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditOut(BaseModel):
    id: str
    actor_id: str | None
    action: str
    target_type: str | None
    target_id: str | None
    details: dict
    ip: str | None
    created_at: datetime


@router.get("", response_model=list[AuditOut])
def list_events(
    limit: int = Query(default=100, le=500),
    action: str | None = None,
    ctx: OrgContext = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
) -> list[AuditOut]:
    stmt = select(AuditEvent).where(AuditEvent.org_id == ctx.org_id)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    rows = db.scalars(stmt.order_by(AuditEvent.created_at.desc()).limit(limit)).all()
    return [AuditOut.model_validate(r, from_attributes=True) for r in rows]
