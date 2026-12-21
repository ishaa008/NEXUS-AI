from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from nexus.agents.router import router as agents_router
from nexus.audit.router import router as audit_router
from nexus.auth.router import router as auth_router
from nexus.chat.router import router as chat_router
from nexus.core.config import get_settings
from nexus.core.errors import install_error_handlers
from nexus.core.logging import configure_logging
from nexus.db.session import init_db
from nexus.documents.router import router as documents_router
from nexus.evaluation.router import router as evaluation_router
from nexus.monitoring import metrics
from nexus.monitoring.router import router as monitoring_router
from nexus.orgs.router import router as orgs_router
from nexus.search.router import router as search_router
from nexus.settings.router import router as settings_router


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Dev convenience. In prod, run migrations as a deploy step instead (docs/ARCHITECTURE.md).
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    app = FastAPI(
        title="Nexus AI API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.is_prod else "/docs",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", "X-Org-Id", "X-Request-Id"],
    )
    metrics.install(app)
    install_error_handlers(app)

    app.include_router(monitoring_router)
    for r in (
        auth_router,
        orgs_router,
        documents_router,
        search_router,
        chat_router,
        agents_router,
        evaluation_router,
        audit_router,
        settings_router,
    ):
        app.include_router(r, prefix="/api/v1")
    return app


app = create_app()
