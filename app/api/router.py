"""Rotas da API (stub da Fase 0; T8 substitui). Spec 00, §5.9."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Response
from sqlalchemy import text

from app.api.services import ApiServices
from app.core.logging import get_logger
from app.domain.deps import Deps

logger = get_logger(__name__)

HEALTH_TIMEOUT_SECONDS = 2.0


def build_router(deps: Deps) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    async def health(response: Response) -> dict[str, str]:
        async def ping() -> None:
            async with deps.session_factory() as session:
                await session.execute(text("SELECT 1"))

        try:
            await asyncio.wait_for(ping(), timeout=HEALTH_TIMEOUT_SECONDS)
        except Exception as exc:
            logger.warning("health.db_error", exc_info=exc)  # o formatter grava só o tipo
            response.status_code = 503
            return {"status": "degraded", "database": "error"}
        return {"status": "ok", "database": "ok"}

    return router


def build_router_with(deps: Deps, services: ApiServices) -> APIRouter:
    raise NotImplementedError("T8: build_router_with")
