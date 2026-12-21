from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.audit.service import record
from nexus.auth.deps import get_current_user
from nexus.auth.security import create_access_token, hash_password, verify_password
from nexus.core.errors import Conflict, Unauthorized
from nexus.db.models import Membership, Organization, Role, User
from nexus.db.session import get_db

router = APIRouter(prefix="/auth", tags=["auth"])


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


class RegisterBody(Credentials):
    org_name: str = Field(default="My workspace", min_length=1, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class OrgOut(BaseModel):
    id: str
    name: str
    role: str


class MeOut(BaseModel):
    id: str
    email: str
    orgs: list[OrgOut]


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@router.post("/register", response_model=TokenOut, status_code=201)
def register(body: RegisterBody, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise Conflict("Email already registered")
    user = User(email=email, password_hash=hash_password(body.password))
    org = Organization(name=body.org_name)
    db.add_all([user, org])
    db.flush()
    db.add(Membership(user_id=user.id, org_id=org.id, role=Role.owner))
    record(db, action="auth.register", org_id=org.id, actor_id=user.id, ip=_client_ip(request))
    db.commit()
    return TokenOut(access_token=create_access_token(user.id))


@router.post("/login", response_model=TokenOut)
def login(body: Credentials, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        record(
            db,
            action="auth.login_failed",
            details={"email": body.email.lower()},
            ip=_client_ip(request),
        )
        db.commit()
        raise Unauthorized("Invalid email or password")
    record(db, action="auth.login", actor_id=user.id, ip=_client_ip(request))
    db.commit()
    return TokenOut(access_token=create_access_token(user.id))


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> MeOut:
    memberships = db.scalars(select(Membership).where(Membership.user_id == user.id)).all()
    return MeOut(
        id=user.id,
        email=user.email,
        orgs=[OrgOut(id=m.org_id, name=m.org.name, role=m.role) for m in memberships],
    )
