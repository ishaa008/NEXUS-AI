from typing import Any

from sqlalchemy.orm import Session

from nexus.db.models import AuditEvent


def record(
    db: Session,
    *,
    action: str,
    org_id: str | None = None,
    actor_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    """Append an audit event in the caller's transaction (commits with the change it records)."""
    db.add(
        AuditEvent(
            org_id=org_id,
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details or {},
            ip=ip,
        )
    )


def record_ctx(db: Session, ctx, action: str, **kwargs: Any) -> None:
    record(db, action=action, org_id=ctx.org_id, actor_id=ctx.user.id, ip=ctx.ip, **kwargs)
