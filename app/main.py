"""Aplicação FastAPI (spec 00, §5.10). Uso: `uvicorn app.main:create_app --factory`."""

from __future__ import annotations

from fastapi import FastAPI

from app.api.router import build_router
from app.core.logging import configure_logging
from app.domain.deps import Deps
from app.wiring import build_deps


def create_app(deps: Deps | None = None) -> FastAPI:
    deps = deps or build_deps()
    configure_logging(deps.settings.log_level)
    docs = deps.settings.app_env != "production"
    app = FastAPI(
        title=deps.settings.app_name,
        docs_url="/docs" if docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.include_router(build_router(deps), prefix="/api/v1")
    app.state.deps = deps
    return app
