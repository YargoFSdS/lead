"""Rota de saúde (spec 08, R3). Sem chave; `SELECT 1` com prazo."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Response
from sqlalchemy import text

from app.api.route_class import ROUTE_HEALTH
from app.api.schemas import HealthResponse
from app.core.logging import get_logger
from app.domain.deps import Deps

logger = get_logger(__name__)


def register(router: APIRouter, deps: Deps, timeout_seconds: float) -> None:
    @router.get("/health", name=ROUTE_HEALTH, response_model=HealthResponse)
    async def health(response: Response) -> HealthResponse:
        async def ping() -> None:
            async with deps.session_factory() as session:
                await session.execute(text("SELECT 1"))

        try:
            await asyncio.wait_for(ping(), timeout=timeout_seconds)
        except Exception as exc:
            logger.warning("health.db_error", exc_info=exc)  # o formatter grava só o tipo
            response.status_code = 503
            return HealthResponse(status="degraded", database="error")
        return HealthResponse(status="ok", database="ok")
