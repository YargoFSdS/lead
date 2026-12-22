"""Rota de importação (spec 08, §5.2 bloco 2). Corpo real na T8-32."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.route_class import ROUTE_IMPORTS
from app.api.services import ApiServices
from app.domain.deps import Deps


def register(router: APIRouter, deps: Deps, services: ApiServices) -> None:
    @router.post("/imports", name=ROUTE_IMPORTS, status_code=201)
    async def create_import() -> None:
        raise NotImplementedError("T8: POST /imports")
