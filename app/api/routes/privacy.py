"""Rota de supressão (spec 08, §5.2 bloco 7). Corpo real na T8-31."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.services import ApiServices
from app.domain.deps import Deps


def register(router: APIRouter, deps: Deps, services: ApiServices) -> None:
    @router.post("/privacy/suppressions", name="create_suppression")
    async def create_suppression() -> None:
        raise NotImplementedError("T8: POST /privacy/suppressions")
