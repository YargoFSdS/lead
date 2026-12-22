"""Estimativa de job (stub da Fase 0; T7 substitui). Spec 00, §5.9."""

from uuid import UUID

from app.domain.deps import Deps
from app.domain.models import JobEstimate, JobOptions


async def estimate_job(
    deps: Deps, *, import_id: UUID, max_companies: int | None, options: JobOptions
) -> JobEstimate:
    raise NotImplementedError("T7: estimate_job")
