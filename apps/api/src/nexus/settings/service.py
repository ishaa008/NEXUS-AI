from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from nexus.db.models import OrgSettings


class OrgSettingsModel(BaseModel):
    """Per-organization knobs. Unknown keys are rejected so typos fail loudly."""

    model_config = {"extra": "forbid"}

    retrieval_top_k: int | None = Field(default=None, ge=1, le=20)
    system_instructions: str | None = Field(default=None, max_length=4000)
    agents_enabled: bool = True
    audit_retention_days: int = Field(default=365, ge=30, le=3650)


def get_org_settings(db: Session, org_id: str) -> OrgSettingsModel:
    row = db.get(OrgSettings, org_id)
    return OrgSettingsModel.model_validate(row.data if row else {})


def save_org_settings(db: Session, org_id: str, value: OrgSettingsModel) -> OrgSettingsModel:
    row = db.get(OrgSettings, org_id)
    if row is None:
        row = OrgSettings(org_id=org_id, data={})
        db.add(row)
    row.data = value.model_dump()
    return value
