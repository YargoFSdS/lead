"""Rotas da API (stub da Fase 0; T8 substitui). Spec 00, §5.9."""

from __future__ import annotations

from fastapi import APIRouter, Response
from sqlalchemy import text

from app.domain.deps import Deps


def build_router(deps: Deps) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    async def health(response: Response) -> dict[str, str]:
        try:
            async with deps.session_factory() as session:
                await session.execute(text("SELECT 1"))
        except Exception:
            response.status_code = 503
            return {"status": "degraded", "database": "error"}
        return {"status": "ok", "database": "ok"}

    return router
