from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from nexus.agents.runner import run_agent
from nexus.audit.service import record_ctx
from nexus.auth.deps import OrgContext, require_role
from nexus.core.errors import Forbidden
from nexus.db.models import Role
from nexus.db.session import get_db
from nexus.settings.service import get_org_settings

router = APIRouter(prefix="/agents", tags=["agents"])


class AgentRunBody(BaseModel):
    task: str = Field(min_length=1, max_length=4000)


class AgentRunOut(BaseModel):
    output: str
    steps: list[dict]
    stop_reason: str


@router.post("/research", response_model=AgentRunOut)
def research(
    body: AgentRunBody,
    ctx: OrgContext = Depends(require_role(Role.member)),
    db: Session = Depends(get_db),
) -> AgentRunOut:
    if not get_org_settings(db, ctx.org_id).agents_enabled:
        raise Forbidden("Agents are disabled for this organization")
    result = run_agent(db, ctx.org_id, body.task)
    record_ctx(
        db,
        ctx,
        "agent.run",
        details={"tools": [s["tool"] for s in result.steps], "stop_reason": result.stop_reason},
    )
    db.commit()
    return AgentRunOut(output=result.output, steps=result.steps, stop_reason=result.stop_reason)
