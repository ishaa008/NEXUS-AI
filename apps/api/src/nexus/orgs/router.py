from fastapi import APIRouter, Depends
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.audit.service import record, record_ctx
from nexus.auth.deps import OrgContext, get_current_user, get_org_context, require_role
from nexus.core.errors import Conflict, Forbidden, NotFound
from nexus.db.models import Membership, Organization, Role, User
from nexus.db.session import get_db

router = APIRouter(prefix="/orgs", tags=["orgs"])


class OrgCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class OrgOut(BaseModel):
    id: str
    name: str


class MemberOut(BaseModel):
    user_id: str
    email: str
    role: str


class MemberAdd(BaseModel):
    email: EmailStr
    role: Role = Role.member


@router.post("", response_model=OrgOut, status_code=201)
def create_org(
    body: OrgCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> OrgOut:
    org = Organization(name=body.name)
    db.add(org)
    db.flush()
    db.add(Membership(user_id=user.id, org_id=org.id, role=Role.owner))
    record(db, action="org.create", org_id=org.id, actor_id=user.id)
    db.commit()
    return OrgOut(id=org.id, name=org.name)


@router.get("/current/members", response_model=list[MemberOut])
def list_members(
    ctx: OrgContext = Depends(get_org_context), db: Session = Depends(get_db)
) -> list[MemberOut]:
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.org_id == ctx.org_id)
    ).all()
    return [MemberOut(user_id=u.id, email=u.email, role=m.role) for m, u in rows]


@router.post("/current/members", response_model=MemberOut, status_code=201)
def add_member(
    body: MemberAdd,
    ctx: OrgContext = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
) -> MemberOut:
    if body.role == Role.owner and ctx.role != Role.owner:
        raise Forbidden("Only owners can add owners")
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        # Invitations for unregistered emails are a TODO (needs an email provider).
        raise NotFound("No user with that email")
    exists = db.scalar(
        select(Membership).where(Membership.org_id == ctx.org_id, Membership.user_id == user.id)
    )
    if exists:
        raise Conflict("Already a member")
    db.add(Membership(user_id=user.id, org_id=ctx.org_id, role=body.role))
    record_ctx(
        db,
        ctx,
        "org.member_add",
        target_type="user",
        target_id=user.id,
        details={"role": body.role.value},
    )
    db.commit()
    return MemberOut(user_id=user.id, email=user.email, role=body.role)
