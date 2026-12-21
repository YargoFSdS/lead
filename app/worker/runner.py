"""Worker (spec 00 §5.9). Versão mínima da Fase 0; a T7 a substitui."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from uuid import UUID

from app.core.errors import AppError, BudgetExceededError
from app.core.logging import get_logger
from app.domain.constants import SEED_PAGE_SIZE
from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, JobStatus, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.pipeline import FIRST_STEP, resolve_next_step
from app.domain.ports import StepHandler
from app.repositories import companies as companies_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import JobRow
from app.repositories.types import ClaimedItem

logger = get_logger(__name__)

_OPEN_JOB_STATUSES = frozenset({JobStatus.RUNNING, JobStatus.PAUSED_BUDGET})


async def _admit_queued_jobs(deps: Deps) -> None:
    async with deps.session_factory() as session:
        for job in await jobs_repo.list_jobs_by_status(session, {JobStatus.QUEUED}):
            await jobs_repo.set_job_status(
                session,
                job.id,
                JobStatus.RUNNING,
                now=deps.clock.now(),
                expected={JobStatus.QUEUED},
            )
        await session.commit()


async def _seed_job(deps: Deps, job_id: UUID) -> None:
    """Semeia a primeira etapa das empresas do job, uma transação por página (R32)."""
    while True:
        async with deps.session_factory() as session:
            job = await jobs_repo.get_job(session, job_id)
            if job is None or job.seeded_at is not None or job.status not in _OPEN_JOB_STATUSES:
                return
            now = deps.clock.now()
            limit = SEED_PAGE_SIZE
            if job.max_companies is not None:
                seeded = job.counters.get("worker.companies_seeded", 0)
                limit = min(limit, job.max_companies - seeded)
            page = (
                await companies_repo.list_companies_for_seeding(
                    session, job.import_id, after_cnpj=job.seed_cursor, limit=limit
                )
                if limit > 0
                else []
            )
            if not page:
                await jobs_repo.set_seed_progress(
                    session, job_id, cursor=job.seed_cursor, done=True, now=now
                )
                await session.commit()
                return
            await items_repo.enqueue_items(
                session, job_id, [c.company_id for c in page], FIRST_STEP, now=now
            )
            await jobs_repo.increment_counters(
                session, job_id, {"worker.companies_seeded": len(page)}
            )
            await jobs_repo.set_seed_progress(
                session, job_id, cursor=page[-1].cnpj, done=False, now=now
            )
            await session.commit()


async def _seed_pending_jobs(deps: Deps) -> None:
    async with deps.session_factory() as session:
        jobs: list[JobRow] = await jobs_repo.list_jobs_by_status(session, _OPEN_JOB_STATUSES)
    for job in jobs:
        if job.seeded_at is None:
            await _seed_job(deps, job.id)


async def _claim_one(deps: Deps) -> ClaimedItem | None:
    async with deps.session_factory() as session:
        claimed = await items_repo.claim_items(session, now=deps.clock.now(), limit=1)
        await session.commit()
    return claimed[0] if claimed else None


async def _execute(
    handlers: Mapping[Step, StepHandler], item: ClaimedItem
) -> StepResult | Exception:
    handler = handlers.get(item.step)
    if handler is None:
        return AppError("", error_code="WORKER_HANDLER_NOT_REGISTERED")
    context = StepContext(
        job_id=item.job_id,
        job_item_id=item.id,
        company_id=item.company_id,
        step=item.step,
        options=item.options,
        attempt=item.attempt,
    )
    try:
        return await handler.handle(context)
    except Exception as error:
        return error


async def _record_outcome(deps: Deps, item: ClaimedItem, outcome: StepResult | Exception) -> None:
    now = deps.clock.now()
    async with deps.session_factory() as session:
        if isinstance(outcome, StepResult):
            status = (
                JobItemStatus.SKIPPED
                if outcome.outcome is StepOutcome.SKIPPED
                else JobItemStatus.DONE
            )
            kept = await items_repo.complete_item(
                session,
                item,
                status=status,
                now=now,
                next_step=resolve_next_step(outcome.next_step, item.options),
                counters=outcome.counters,
            )
        elif isinstance(outcome, BudgetExceededError):
            kept = await items_repo.mark_waiting_budget(
                session, item, now=now, counters={"worker.budget_denied": 1}
            )
            if kept:
                await jobs_repo.set_job_status(
                    session,
                    item.job_id,
                    JobStatus.PAUSED_BUDGET,
                    now=now,
                    expected={JobStatus.RUNNING},
                )
                await items_repo.park_paid_items(session, item.job_id, now=now)
        elif isinstance(outcome, AppError):
            kept = await items_repo.fail_item(session, item, error_code=outcome.code, now=now)
        else:
            logger.error("worker.item_unexpected_error", exc_info=outcome)
            kept = await items_repo.fail_item(session, item, error_code="UNEXPECTED", now=now)
        if not kept:
            await jobs_repo.increment_counters(session, item.job_id, {"worker.lease_lost": 1})
            logger.warning("worker.lease_lost", extra={"job_item_id": str(item.id)})
        await session.commit()


async def _finish_jobs(deps: Deps) -> None:
    """Varreduras de V06 e condição de fim do job (§5.2)."""
    now = deps.clock.now()
    async with deps.session_factory() as session:
        await items_repo.park_paid_items(session, None, now=now)
        await items_repo.cancel_open_items(session, None, now=now)
        for job in await jobs_repo.list_jobs_by_status(session, _OPEN_JOB_STATUSES):
            if job.seeded_at is None:
                continue
            counts = await items_repo.count_items_by_status(session, job.id)
            if counts.get(JobItemStatus.PENDING, 0) or counts.get(JobItemStatus.RUNNING, 0):
                continue
            if job.status is JobStatus.RUNNING:
                final = (
                    JobStatus.COMPLETED_WITH_ERRORS
                    if counts.get(JobItemStatus.FAILED, 0)
                    else JobStatus.COMPLETED
                )
                await jobs_repo.set_job_status(
                    session, job.id, final, now=now, expected={JobStatus.RUNNING}
                )
            elif job.finished_at is None:
                await jobs_repo.mark_job_finished(session, job.id, now=now)
        await session.commit()


async def run_until_idle(
    deps: Deps, handlers: Mapping[Step, StepHandler], *, max_items: int | None = None
) -> int:
    """Worker mínimo (sequencial, sem retry; T7 substitui). Devolve os itens executados."""
    await _admit_queued_jobs(deps)
    await _seed_pending_jobs(deps)
    executed = 0
    while max_items is None or executed < max_items:
        item = await _claim_one(deps)
        if item is None:
            break
        await _record_outcome(deps, item, await _execute(handlers, item))
        executed += 1
    await _finish_jobs(deps)
    return executed


async def run_worker(
    deps: Deps, handlers: Mapping[Step, StepHandler], *, stop: asyncio.Event | None = None
) -> None:
    """Laço do worker: `run_until_idle`, dorme 1 s e repete até `stop` (T7 substitui)."""
    stop = stop if stop is not None else asyncio.Event()
    while not stop.is_set():
        await run_until_idle(deps, handlers)
        if stop.is_set():
            break
        await deps.clock.sleep(1.0)
