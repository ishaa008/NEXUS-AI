from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from nexus.audit.service import record_ctx
from nexus.auth.deps import OrgContext, get_org_context, require_role
from nexus.db.models import Role
from nexus.db.session import get_db
from nexus.settings.service import OrgSettingsModel, get_org_settings, save_org_settings

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=OrgSettingsModel)
def read_settings(
    ctx: OrgContext = Depends(get_org_context), db: Session = Depends(get_db)
) -> OrgSettingsModel:
    return get_org_settings(db, ctx.org_id)


@router.put("", response_model=OrgSettingsModel)
def update_settings(
    body: OrgSettingsModel,
    ctx: OrgContext = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
) -> OrgSettingsModel:
    before = get_org_settings(db, ctx.org_id).model_dump()
    saved = save_org_settings(db, ctx.org_id, body)
    changed = {k: v for k, v in saved.model_dump().items() if before.get(k) != v}
    record_ctx(db, ctx, "settings.update", details={"changed": sorted(changed)})
    db.commit()
    return saved
