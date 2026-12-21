from dataclasses import dataclass

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.auth.security import decode_access_token
from nexus.core.errors import Forbidden, Unauthorized
from nexus.db.models import ROLE_RANK, Membership, Role, User
from nexus.db.session import get_db


def get_current_user(
    authorization: str | None = Header(default=None), db: Session = Depends(get_db)
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized("Missing bearer token")
    user = db.get(User, decode_access_token(authorization[7:].strip()))
    if user is None:
        raise Unauthorized("User no longer exists")
    return user


@dataclass(frozen=True)
class OrgContext:
    """The caller, the org they are acting in, and their role there.

    Every org-scoped query must filter by ctx.org_id: this is the tenancy boundary.
    """

    user: User
    org_id: str
    role: Role
    ip: str | None

    def has_role(self, minimum: Role) -> bool:
        return ROLE_RANK[self.role] >= ROLE_RANK[minimum]


def get_org_context(
    request: Request,
    x_org_id: str | None = Header(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrgContext:
    if not x_org_id:
        raise Forbidden("X-Org-Id header is required")
    membership = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.org_id == x_org_id)
    )
    if membership is None:
        # Same response whether the org exists or not: don't leak org ids.
        raise Forbidden("Not a member of this organization")
    ip = request.client.host if request.client else None
    return OrgContext(user=user, org_id=x_org_id, role=Role(membership.role), ip=ip)


def require_role(minimum: Role):
    def _dep(ctx: OrgContext = Depends(get_org_context)) -> OrgContext:
        if not ctx.has_role(minimum):
            raise Forbidden(f"Requires role {minimum.value} or higher")
        return ctx

    return _dep
