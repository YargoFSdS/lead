"""Semeadura paginada (spec 07, R3).

Uma página por chamada, em uma transação. O job é travado (`FOR NO KEY UPDATE`) e relido dentro
da transação: o `JobRow` recebido pode estar velho (duas chamadas com o mesmo objeto, por
exemplo), e o cursor e o contador vivem no banco.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.domain.constants import SEED_PAGE_SIZE
from app.domain.deps import Deps
from app.domain.enums import Step
from app.repositories import companies as companies_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import JobRow

logger = get_logger(__name__)

_COUNTER = "worker.companies_seeded"


async def _lock_job(
    session: AsyncSession, job_id: UUID
) -> tuple[str | None, dict[str, int], datetime | None]:
    """Trava a linha do job e devolve (cursor, contadores, seeded_at) como estão no banco."""
    row = (
        await session.execute(
            select(JobRow.seed_cursor, JobRow.counters, JobRow.seeded_at)
            .where(JobRow.id == job_id)
            .with_for_update(of=JobRow)
        )
    ).one()
    return row.seed_cursor, row.counters, row.seeded_at


async def seed_next_page(deps: Deps, job: JobRow) -> bool:
    """Semeia no máximo uma página do job; devolve `True` quando a semeadura terminou."""
    now = deps.clock.now()
    async with deps.session_factory() as session:
        cursor, counters, seeded_at = await _lock_job(session, job.id)
        if seeded_at is not None:
            await session.commit()
            return True

        seeded_so_far = counters.get(_COUNTER, 0)
        restante = None if job.max_companies is None else job.max_companies - seeded_so_far
        limit = SEED_PAGE_SIZE if restante is None else min(SEED_PAGE_SIZE, restante)

        created = 0
        if limit == 0:
            done = True
        else:
            page = await companies_repo.list_companies_for_seeding(
                session, job.import_id, after_cnpj=cursor, limit=limit
            )
            created = await items_repo.enqueue_items(
                session,
                job.id,
                [row.company_id for row in page],
                Step.REGISTRY,
                now=now,
            )
            if created:
                await jobs_repo.increment_counters(session, job.id, {_COUNTER: created})
            if page:
                cursor = page[-1].cnpj
            done = len(page) < limit or (restante is not None and restante - created <= 0)

        await jobs_repo.set_seed_progress(session, job.id, cursor=cursor, done=done, now=now)
        await session.commit()

    logger.info(
        "worker.job.seeded",
        extra={"job_id": str(job.id), "items_created": created, "done": done},
    )
    return done
