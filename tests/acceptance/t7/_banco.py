"""Leituras do banco para os cenários da T7: sempre numa sessão nova da `fabrica`."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select

from app.domain.enums import JobItemStatus, Step
from app.repositories.models import CompanyRow, JobItemRow, JobRow, ProviderUsageRow


async def job(fabrica: Any, job_id: UUID) -> JobRow:
    async with fabrica() as session:
        row = (await session.execute(select(JobRow).where(JobRow.id == job_id))).scalar_one()
    return row


async def jobs(fabrica: Any) -> list[JobRow]:
    async with fabrica() as session:
        return list((await session.execute(select(JobRow))).scalars())


async def itens(fabrica: Any, job_id: UUID) -> list[JobItemRow]:
    """Itens do job na ordem de criação (`seq`)."""
    async with fabrica() as session:
        result = await session.execute(
            select(JobItemRow).where(JobItemRow.job_id == job_id).order_by(JobItemRow.seq)
        )
        return list(result.scalars())


async def item(fabrica: Any, job_id: UUID, company_id: UUID, step: Step) -> JobItemRow | None:
    async with fabrica() as session:
        result = await session.execute(
            select(JobItemRow).where(
                JobItemRow.job_id == job_id,
                JobItemRow.company_id == company_id,
                JobItemRow.step == step,
            )
        )
        return result.scalar_one_or_none()


async def usos(fabrica: Any, job_id: UUID | None = None) -> list[ProviderUsageRow]:
    """Linhas de uso do provedor; todas se `job_id` for `None`."""
    stmt = select(ProviderUsageRow).order_by(ProviderUsageRow.created_at, ProviderUsageRow.id)
    if job_id is not None:
        stmt = stmt.where(ProviderUsageRow.job_id == job_id)
    async with fabrica() as session:
        return list((await session.execute(stmt)).scalars())


async def contagem_por_status(fabrica: Any, job_id: UUID) -> dict[JobItemStatus, int]:
    async with fabrica() as session:
        result = await session.execute(select(JobItemRow.status).where(JobItemRow.job_id == job_id))
        return dict(Counter(result.scalars()))


async def conta_empresas(fabrica: Any) -> int:
    async with fabrica() as session:
        return int(await session.scalar(select(func.count()).select_from(CompanyRow)) or 0)


async def proximo_retry(
    fabrica: Any, agora: datetime, *, job_id: UUID | None = None
) -> datetime | None:
    """Menor `next_retry_at` futuro entre os itens `PENDING` (do job, se dado)."""
    stmt = select(func.min(JobItemRow.next_retry_at)).where(
        JobItemRow.status == JobItemStatus.PENDING, JobItemRow.next_retry_at > agora
    )
    if job_id is not None:
        stmt = stmt.where(JobItemRow.job_id == job_id)
    async with fabrica() as session:
        return await session.scalar(stmt)
