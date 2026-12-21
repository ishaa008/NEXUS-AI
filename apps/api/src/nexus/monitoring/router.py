from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from nexus.core.errors import ServiceUnavailable
from nexus.db.session import get_db
from nexus.monitoring.metrics import render

router = APIRouter(tags=["monitoring"])


@router.get("/healthz")
def healthz() -> dict:
    """Liveness: the process is up."""
    return {"status": "ok"}


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> dict:
    """Readiness: dependencies reachable."""
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise ServiceUnavailable("database unreachable") from exc
    return {"status": "ready"}


@router.get("/metrics", response_class=PlainTextResponse)
def metrics() -> str:
    # Expose only on the internal network (see docs/SECURITY.md).
    return render()
