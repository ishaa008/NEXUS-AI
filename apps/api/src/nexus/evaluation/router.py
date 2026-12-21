from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.audit.service import record_ctx
from nexus.auth.deps import OrgContext, require_role
from nexus.db.models import EvalRun, Role
from nexus.db.session import get_db
from nexus.evaluation.runner import EvalCase, run_eval

router = APIRouter(prefix="/evaluation", tags=["evaluation"])


class EvalRequest(BaseModel):
    cases: list[EvalCase] = Field(min_length=1, max_length=200)
    k: int = Field(default=5, ge=1, le=20)
    with_answers: bool = False


class EvalRunOut(BaseModel):
    id: str
    metrics: dict
    results: list[dict]
    created_at: datetime


@router.post("/runs", response_model=EvalRunOut, status_code=201)
def create_run(
    body: EvalRequest,
    ctx: OrgContext = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
) -> EvalRunOut:
    """Evaluate against the org's own documents. Synchronous: keep case counts small."""
    metrics, results = run_eval(
        db, ctx.org_id, body.cases, k=body.k, with_answers=body.with_answers
    )
    run = EvalRun(org_id=ctx.org_id, metrics=metrics, results=results)
    db.add(run)
    record_ctx(db, ctx, "evaluation.run", details=metrics)
    db.commit()
    return EvalRunOut.model_validate(run, from_attributes=True)


@router.get("/runs", response_model=list[EvalRunOut])
def list_runs(
    ctx: OrgContext = Depends(require_role(Role.admin)), db: Session = Depends(get_db)
) -> list[EvalRunOut]:
    rows = db.scalars(
        select(EvalRun)
        .where(EvalRun.org_id == ctx.org_id)
        .order_by(EvalRun.created_at.desc())
        .limit(50)
    ).all()
    return [EvalRunOut.model_validate(r, from_attributes=True) for r in rows]
