"""Rota de exportação (spec 08, §5.2 bloco 6). Corpo real na T8-36 em diante."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.services import ApiServices
from app.domain.deps import Deps


def register(router: APIRouter, deps: Deps, services: ApiServices) -> None:
    @router.post("/exports", name="create_export")
    async def create_export() -> None:
        raise NotImplementedError("T8: POST /exports")
