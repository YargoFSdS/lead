"""Rotas de jobs (spec 08, §5.2 blocos 3 a 5). Corpos reais nas T8-33 e T8-34."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from app.api.services import ApiServices
from app.domain.deps import Deps


def register(router: APIRouter, deps: Deps, services: ApiServices) -> None:
    @router.post("/jobs", name="create_job", status_code=202)
    async def create_job() -> None:
        raise NotImplementedError("T8: POST /jobs")

    @router.get("/jobs/{job_id}", name="get_job")
    async def get_job(job_id: UUID) -> None:
        raise NotImplementedError("T8: GET /jobs/{job_id}")

    @router.post("/jobs/{job_id}/cancel", name="cancel_job")
    async def cancel_job(job_id: UUID) -> None:
        raise NotImplementedError("T8: POST /jobs/{job_id}/cancel")
