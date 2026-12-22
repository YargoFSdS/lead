"""Admissão de jobs e finalização (spec 07, R2, R15, R16)."""

from __future__ import annotations

from uuid import UUID

from app.domain.deps import Deps
from app.repositories.models import JobRow


async def sweep(deps: Deps) -> None:
    raise NotImplementedError("T7: sweep")


async def admit_jobs(deps: Deps) -> list[UUID]:
    raise NotImplementedError("T7: admit_jobs")


async def active_jobs(deps: Deps) -> list[JobRow]:
    raise NotImplementedError("T7: active_jobs")


async def finish_job(deps: Deps, job: JobRow, *, busy: bool) -> None:
    raise NotImplementedError("T7: finish_job")


async def fail_job(deps: Deps, job_id: UUID, error: BaseException) -> None:
    raise NotImplementedError("T7: fail_job")
