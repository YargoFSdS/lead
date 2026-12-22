"""Admissão de jobs e finalização (spec 07, R2, R15, R16)."""

from __future__ import annotations

from uuid import UUID

from app.core.logging import get_logger
from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, JobStatus
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import JobRow
from app.worker.job_state import allowed_sources

logger = get_logger(__name__)

_ACTIVE = frozenset({JobStatus.RUNNING, JobStatus.PAUSED_BUDGET})


async def sweep(deps: Deps) -> None:
    """Passo 1 do ciclo: varreduras e posse esgotada, numa transação (R5, R12e, R15)."""
    now = deps.clock.now()
    async with deps.session_factory() as session:
        await items_repo.park_paid_items(session, None, now=now)
        await items_repo.cancel_open_items(session, None, now=now)
        failed = await items_repo.fail_exhausted_leases(session, now=now)
        await session.commit()
    for item in failed:
        logger.warning(
            "worker.item.failed",
            extra={
                "job_id": str(item.job_id),
                "step": item.step.value,
                "attempt": item.attempt,
                "error_code": "WORKER_MAX_ATTEMPTS_EXCEEDED",
            },
        )


async def admit_jobs(deps: Deps) -> list[UUID]:
    """R2: admite os `QUEUED` mais antigos enquanto houver vaga; devolve os admitidos."""
    limit = deps.settings.max_concurrent_jobs
    admitted: list[UUID] = []
    async with deps.session_factory() as session:
        running = await jobs_repo.list_jobs_by_status(session, _ACTIVE)
        occupying = sum(
            1 for job in running if job.status is JobStatus.RUNNING or job.finished_at is None
        )
        queued = await jobs_repo.list_jobs_by_status(session, {JobStatus.QUEUED})
        for job in queued:
            if occupying >= limit:
                break
            changed = await jobs_repo.set_job_status(
                session,
                job.id,
                JobStatus.RUNNING,
                now=deps.clock.now(),
                expected=allowed_sources(JobStatus.RUNNING),
            )
            if changed:
                occupying += 1
                admitted.append(job.id)
        await session.commit()
    for job_id in admitted:
        logger.info("worker.job.admitted", extra={"job_id": str(job_id)})
    return admitted


async def active_jobs(deps: Deps) -> list[JobRow]:
    """Jobs `RUNNING` e `PAUSED_BUDGET`, em ordem `(created_at, id)`."""
    async with deps.session_factory() as session:
        return await jobs_repo.list_jobs_by_status(session, _ACTIVE)


async def finish_job(deps: Deps, job: JobRow, *, busy: bool) -> None:
    """R16 e fim do job pausado (R15): só age sem tarefa em andamento e com o lote semeado."""
    if busy or job.seeded_at is None or job.status not in _ACTIVE:
        return
    now = deps.clock.now()
    async with deps.session_factory() as session:
        counts = await items_repo.count_items_by_status(session, job.id)
        if counts.get(JobItemStatus.PENDING, 0) or counts.get(JobItemStatus.RUNNING, 0):
            return
        if job.status is JobStatus.PAUSED_BUDGET:
            if job.finished_at is None:
                await jobs_repo.mark_job_finished(session, job.id, now=now)
                await session.commit()
            return
        target = (
            JobStatus.COMPLETED_WITH_ERRORS
            if counts.get(JobItemStatus.FAILED, 0)
            else JobStatus.COMPLETED
        )
        changed = await jobs_repo.set_job_status(
            session, job.id, target, now=now, expected={JobStatus.RUNNING}
        )
        await session.commit()
    if changed:
        logger.info("worker.job.finished", extra={"job_id": str(job.id), "status": target.value})


async def fail_job(deps: Deps, job_id: UUID, error: BaseException) -> None:
    """Falha de coordenação (R16): job `FAILED`, itens abertos `CANCELLED`; só o tipo é logado."""
    now = deps.clock.now()
    async with deps.session_factory() as session:
        changed = await jobs_repo.set_job_status(
            session,
            job_id,
            JobStatus.FAILED,
            now=now,
            expected={JobStatus.RUNNING, JobStatus.PAUSED_BUDGET},
        )
        if changed:
            await jobs_repo.increment_counters(session, job_id, {"worker.job_errors": 1})
            await items_repo.cancel_open_items(session, job_id, now=now)
        await session.commit()
    logger.error(
        "worker.job.error",
        extra={"job_id": str(job_id), "error_type": type(error).__name__},
    )
