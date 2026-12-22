"""Repositório de jobs (spec 00 §5.7, `jobs.py`; R20, R28): criação, status, contadores."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import BigInteger, Text, cast, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.constants import TERMINAL_JOB_STATUSES
from app.domain.counters import validate_counters
from app.domain.enums import JobStatus
from app.repositories.models import JobRow, ProviderUsageRow
from app.repositories.types import JobCreate


async def create_job(session: AsyncSession, data: JobCreate, *, now: datetime) -> tuple[UUID, bool]:
    """Cria o job `QUEUED` ou devolve o existente para a `idempotency_key`: `(id, criado)`."""
    stmt = (
        insert(JobRow)
        .values(
            id=uuid.uuid4(),
            import_id=data.import_id,
            status=JobStatus.QUEUED,
            options=data.options.model_dump(mode="json"),
            max_companies=data.max_companies,
            budget_usd=data.budget_usd,
            idempotency_key=data.idempotency_key,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(JobRow.id)
    )
    created_id = (await session.execute(stmt)).scalar_one_or_none()
    if created_id is not None:
        return created_id, True
    existing = (
        await session.execute(
            select(JobRow.id).where(JobRow.idempotency_key == data.idempotency_key)
        )
    ).scalar_one_or_none()
    if existing is None:  # linha apagada entre o INSERT e o SELECT: não deveria ocorrer
        raise RuntimeError("job sumiu após conflito")
    return existing, False


async def get_job(session: AsyncSession, job_id: UUID) -> JobRow | None:
    return (await session.execute(select(JobRow).where(JobRow.id == job_id))).scalar_one_or_none()


async def list_jobs_by_status(
    session: AsyncSession, statuses: Collection[JobStatus]
) -> list[JobRow]:
    """Jobs nos status dados, em ordem `(created_at, id)`."""
    result = await session.execute(
        select(JobRow)
        .where(JobRow.status.in_(list(statuses)))
        .order_by(JobRow.created_at, JobRow.id)
    )
    return list(result.scalars())


async def set_job_status(
    session: AsyncSession,
    job_id: UUID,
    status: JobStatus,
    *,
    now: datetime,
    expected: Collection[JobStatus] | None = None,
) -> bool:
    """Comparar-e-trocar; devolve se alterou. `started_at` na primeira ida a RUNNING."""
    values: dict[str, object] = {"status": status}
    if status == JobStatus.RUNNING:
        values["started_at"] = func.coalesce(JobRow.started_at, now)
    if status in TERMINAL_JOB_STATUSES:
        values["finished_at"] = func.coalesce(JobRow.finished_at, now)
    stmt = update(JobRow).where(JobRow.id == job_id)
    if expected is not None:
        stmt = stmt.where(JobRow.status.in_(list(expected)))
    result = await session.execute(stmt.values(**values).returning(JobRow.id))
    return result.first() is not None


async def mark_job_finished(session: AsyncSession, job_id: UUID, *, now: datetime) -> bool:
    """Grava `finished_at` num job `PAUSED_BUDGET` ainda sem término; o status não muda (D04)."""
    result = await session.execute(
        update(JobRow)
        .where(
            JobRow.id == job_id,
            JobRow.status == JobStatus.PAUSED_BUDGET,
            JobRow.finished_at.is_(None),
        )
        .values(finished_at=now)
        .returning(JobRow.id)
    )
    return result.first() is not None


async def increment_counters(
    session: AsyncSession, job_id: UUID, counters: Mapping[str, int]
) -> None:
    """Soma atômica por chave no JSONB, numa única instrução; mapa vazio não toca no banco."""
    validate_counters(counters)
    if not counters:
        return
    pairs: list[object] = []
    for key, value in counters.items():
        current = func.coalesce(cast(JobRow.counters[key].astext, BigInteger), 0)
        pairs.extend([cast(key, Text), current + value])
    await session.execute(
        update(JobRow)
        .where(JobRow.id == job_id)
        .values(counters=JobRow.counters.op("||")(func.jsonb_build_object(*pairs)))
    )


async def set_seed_progress(
    session: AsyncSession, job_id: UUID, *, cursor: str | None, done: bool, now: datetime
) -> None:
    """Grava o cursor da semeadura (CNPJ); com `done`, preenche `seeded_at`."""
    values: dict[str, object] = {"seed_cursor": cursor}
    if done:
        values["seeded_at"] = now
    await session.execute(update(JobRow).where(JobRow.id == job_id).values(**values))


def _check_money(**values: Decimal) -> None:
    """Recusa valor negativo ou não finito (NaN passaria pelos `CHECK >= 0` do banco)."""
    for name, value in values.items():
        if not value.is_finite() or value < 0:
            raise ValueError(f"{name} deve ser um valor finito e não negativo")


async def reserve_budget(session: AsyncSession, job_id: UUID, amount: Decimal) -> bool:
    """Reserva atômica numa só instrução; recusa se o job não está `RUNNING` ou estoura o limite."""
    _check_money(amount=amount)
    if amount == 0:
        return True
    result = await session.execute(
        update(JobRow)
        .where(
            JobRow.id == job_id,
            JobRow.status == JobStatus.RUNNING,
            JobRow.spent_usd + JobRow.reserved_usd + amount <= JobRow.budget_usd,
        )
        .values(reserved_usd=JobRow.reserved_usd + amount)
        .returning(JobRow.id)
    )
    return result.first() is not None


async def settle_budget(
    session: AsyncSession, job_id: UUID, *, reserved: Decimal, actual: Decimal
) -> None:
    """Move `reserved` de reservado para gasto `actual`; vale em qualquer status do job."""
    _check_money(reserved=reserved, actual=actual)
    await session.execute(
        update(JobRow)
        .where(JobRow.id == job_id)
        .values(
            reserved_usd=func.greatest(JobRow.reserved_usd - reserved, 0),
            spent_usd=JobRow.spent_usd + actual,
        )
    )


async def release_budget(session: AsyncSession, job_id: UUID, amount: Decimal) -> None:
    await settle_budget(session, job_id, reserved=amount, actual=Decimal(0))


async def settle_orphan_reservations(
    session: AsyncSession, *, now: datetime
) -> list[tuple[UUID, Decimal]]:
    """Liquida pelo estimado as linhas de uso sem custo real (A14); só na partida do worker."""
    rows = await session.execute(
        update(ProviderUsageRow)
        .where(ProviderUsageRow.job_id.is_not(None), ProviderUsageRow.actual_cost_usd.is_(None))
        .values(
            actual_cost_usd=ProviderUsageRow.estimated_cost_usd,
            metadata_minimized=ProviderUsageRow.metadata_minimized.op("||")(
                func.jsonb_build_object("outcome", "orphan")
            ),
        )
        .returning(ProviderUsageRow.job_id, ProviderUsageRow.estimated_cost_usd)
    )
    totals: dict[UUID, Decimal] = {}
    for job_id, cost in rows.all():
        if job_id is not None:
            totals[job_id] = totals.get(job_id, Decimal(0)) + cost
    for job_id in sorted(totals):
        await settle_budget(session, job_id, reserved=totals[job_id], actual=totals[job_id])
    return sorted(totals.items())
