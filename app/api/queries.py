"""Leitura de progresso do job para `GET /jobs/{job_id}` (spec 08, §5.2 bloco 4, R8). Só leitura."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import ProviderCost
from app.domain.constants import STEP_ORDER
from app.domain.enums import JobItemStatus, Step
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import JobRow, ProviderUsageRow


def fill_progress(
    counts: Mapping[tuple[Step, JobItemStatus], int],
) -> dict[Step, dict[JobItemStatus, int]]:
    """As seis etapas de `STEP_ORDER` x todos os `JobItemStatus`; par ausente vale zero."""
    return {
        etapa: {status: counts.get((etapa, status), 0) for status in JobItemStatus}
        for etapa in STEP_ORDER
    }


@dataclass(frozen=True, slots=True)
class JobStatusData:
    job: JobRow
    progress: dict[Step, dict[JobItemStatus, int]]
    costs: tuple[ProviderCost, ...]


async def _costs_by_provider(session: AsyncSession, job_id: UUID) -> tuple[ProviderCost, ...]:
    # `SUM` ignora nulos: o real de `actual_cost_usd` é a soma dos já informados (NULL se nenhum).
    consulta = (
        select(
            ProviderUsageRow.provider,
            ProviderUsageRow.operation,
            func.sum(ProviderUsageRow.units),
            func.sum(ProviderUsageRow.estimated_cost_usd),
            func.sum(ProviderUsageRow.actual_cost_usd),
        )
        .where(ProviderUsageRow.job_id == job_id)
        .group_by(ProviderUsageRow.provider, ProviderUsageRow.operation)
        .order_by(ProviderUsageRow.provider, ProviderUsageRow.operation)
    )
    linhas = (await session.execute(consulta)).all()
    return tuple(
        ProviderCost(
            provider=provider,
            operation=operation,
            units=int(units),
            estimated_cost_usd=Decimal(estimated),
            actual_cost_usd=None if actual is None else Decimal(actual),
        )
        for provider, operation, units, estimated, actual in linhas
    )


async def load_job_status(session: AsyncSession, job_id: UUID) -> JobStatusData | None:
    """Job, progresso e custo por provedor; `None` se o job não existe. No máximo 3 consultas."""
    job = await jobs_repo.get_job(session, job_id)
    if job is None:
        return None
    counts = await items_repo.count_items_by_step_status(session, job_id)
    costs = await _costs_by_provider(session, job_id)
    return JobStatusData(job=job, progress=fill_progress(counts), costs=costs)
