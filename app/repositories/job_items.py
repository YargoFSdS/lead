"""Repositório da fila de itens do job (spec 00 §5.7, `job_items.py`; R19).

A reserva usa `FOR UPDATE OF job_items SKIP LOCKED`; o token de posse é o próprio `locked_until`.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.constants import (
    JOB_ITEM_LEASE_SECONDS,
    JOB_ITEM_MAX_ATTEMPTS,
    PAID_STEPS,
    STEP_PRIORITY,
)
from app.domain.enums import JobItemStatus, JobStatus, Step
from app.domain.models import JobOptions
from app.repositories.models import JobItemRow, JobRow
from app.repositories.types import ClaimedItem


async def enqueue_items(
    session: AsyncSession,
    job_id: UUID,
    company_ids: Sequence[UUID],
    step: Step,
    *,
    now: datetime,
) -> int:
    """Insere itens `PENDING` na ordem recebida (define `seq`); idempotente; devolve a contagem."""
    if not company_ids:
        return 0
    rows = [
        {
            "id": uuid.uuid4(),
            "job_id": job_id,
            "company_id": company_id,
            "step": step,
            "status": JobItemStatus.PENDING,
            "priority": STEP_PRIORITY[step],
            "created_at": now,
            "updated_at": now,
        }
        for company_id in company_ids
    ]
    result = await session.execute(
        insert(JobItemRow)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["job_id", "company_id", "step"])
        .returning(JobItemRow.id)
    )
    return len(result.all())


def _claimed(row: Any, options: dict[str, Any], locked_until: datetime) -> ClaimedItem:
    return ClaimedItem(
        id=row.id,
        job_id=row.job_id,
        company_id=row.company_id,
        step=row.step,
        attempt=row.attempt_count,
        options=JobOptions.model_validate(options),
        locked_until=locked_until,
    )


async def _job_options(session: AsyncSession, job_ids: set[UUID]) -> dict[UUID, dict[str, Any]]:
    if not job_ids:
        return {}
    result = await session.execute(select(JobRow.id, JobRow.options).where(JobRow.id.in_(job_ids)))
    return dict(result.all())


async def claim_items(
    session: AsyncSession,
    *,
    now: datetime,
    limit: int,
    job_id: UUID | None = None,
    allow_paid: bool = True,
    lease_seconds: int = JOB_ITEM_LEASE_SECONDS,
    max_attempts: int = JOB_ITEM_MAX_ATTEMPTS,
) -> list[ClaimedItem]:
    """Reserva até `limit` itens (R19); quem chama confirma a transação logo em seguida."""
    if limit <= 0:
        return []
    claimable = or_(
        and_(
            JobItemRow.status == JobItemStatus.PENDING,
            or_(JobItemRow.next_retry_at.is_(None), JobItemRow.next_retry_at <= now),
        ),
        and_(
            JobItemRow.status == JobItemStatus.RUNNING,
            JobItemRow.locked_until < now,
            JobItemRow.attempt_count < max_attempts,
        ),
    )
    if allow_paid:
        step_ok = or_(
            JobItemRow.step.not_in(PAID_STEPS),
            JobRow.status == JobStatus.RUNNING,
        )
    else:
        step_ok = JobItemRow.step.not_in(PAID_STEPS)
    pick = (
        select(JobItemRow.id)
        .join(JobRow, JobRow.id == JobItemRow.job_id)
        .where(
            JobRow.status.in_([JobStatus.RUNNING, JobStatus.PAUSED_BUDGET]),
            claimable,
            step_ok,
        )
        .order_by(JobItemRow.priority.desc(), JobItemRow.seq)
        .limit(limit)
        .with_for_update(of=JobItemRow, skip_locked=True)
    )
    if job_id is not None:
        pick = pick.where(JobItemRow.job_id == job_id)
    ids = list((await session.execute(pick)).scalars())
    if not ids:
        return []
    locked_until = now + timedelta(seconds=lease_seconds)
    updated = (
        await session.execute(
            update(JobItemRow)
            .where(JobItemRow.id.in_(ids))
            .values(
                status=JobItemStatus.RUNNING,
                locked_until=locked_until,
                attempt_count=JobItemRow.attempt_count + 1,
                updated_at=now,
            )
            .returning(
                JobItemRow.id,
                JobItemRow.job_id,
                JobItemRow.company_id,
                JobItemRow.step,
                JobItemRow.attempt_count,
                JobItemRow.priority,
                JobItemRow.seq,
            )
        )
    ).all()
    options = await _job_options(session, {row.job_id for row in updated})
    ordered = sorted(updated, key=lambda row: (-row.priority, row.seq))
    return [_claimed(row, options[row.job_id], locked_until) for row in ordered]


async def fail_exhausted_leases(
    session: AsyncSession,
    *,
    now: datetime,
    max_attempts: int = JOB_ITEM_MAX_ATTEMPTS,
    error_code: str = "WORKER_MAX_ATTEMPTS_EXCEEDED",
) -> list[ClaimedItem]:
    """Encerra como `FAILED` o item com posse vencida e tentativas esgotadas (qualquer job)."""
    found = (
        await session.execute(
            select(
                JobItemRow.id,
                JobItemRow.job_id,
                JobItemRow.company_id,
                JobItemRow.step,
                JobItemRow.attempt_count,
                JobItemRow.locked_until,
                JobItemRow.priority,
                JobItemRow.seq,
            )
            .where(
                JobItemRow.status == JobItemStatus.RUNNING,
                JobItemRow.locked_until < now,
                JobItemRow.attempt_count >= max_attempts,
            )
            .order_by(JobItemRow.priority.desc(), JobItemRow.seq)
            .with_for_update(of=JobItemRow)
        )
    ).all()
    if not found:
        return []
    await session.execute(
        update(JobItemRow)
        .where(JobItemRow.id.in_([row.id for row in found]))
        .values(
            status=JobItemStatus.FAILED, error_code=error_code, locked_until=None, updated_at=now
        )
    )
    options = await _job_options(session, {row.job_id for row in found})
    return [_claimed(row, options[row.job_id], row.locked_until) for row in found]


async def extend_lease(
    session: AsyncSession,
    item: ClaimedItem,
    *,
    now: datetime,
    lease_seconds: int = JOB_ITEM_LEASE_SECONDS,
) -> ClaimedItem | None:
    """Renova a posse; devolve o `ClaimedItem` com o token novo, ou `None` se a posse se perdeu."""
    locked_until = now + timedelta(seconds=lease_seconds)
    result = await session.execute(
        update(JobItemRow)
        .where(
            JobItemRow.id == item.id,
            JobItemRow.status == JobItemStatus.RUNNING,
            JobItemRow.locked_until == item.locked_until,
        )
        .values(locked_until=locked_until, updated_at=now)
        .returning(JobItemRow.id)
    )
    if result.first() is None:
        return None
    return ClaimedItem(
        id=item.id,
        job_id=item.job_id,
        company_id=item.company_id,
        step=item.step,
        attempt=item.attempt,
        options=item.options,
        locked_until=locked_until,
    )


async def count_items_by_status(session: AsyncSession, job_id: UUID) -> dict[JobItemStatus, int]:
    """Contagem por status (todas as etapas); status sem itens não aparece."""
    result = await session.execute(
        select(JobItemRow.status, func.count())
        .where(JobItemRow.job_id == job_id)
        .group_by(JobItemRow.status)
    )
    return dict(result.all())


async def count_items_by_step_status(
    session: AsyncSession, job_id: UUID
) -> dict[tuple[Step, JobItemStatus], int]:
    result = await session.execute(
        select(JobItemRow.step, JobItemRow.status, func.count())
        .where(JobItemRow.job_id == job_id)
        .group_by(JobItemRow.step, JobItemRow.status)
    )
    return {(step, status): count for step, status, count in result.all()}


async def count_pending(session: AsyncSession, job_id: UUID, step: Step) -> int:
    count = await session.scalar(
        select(func.count()).where(
            JobItemRow.job_id == job_id,
            JobItemRow.step == step,
            JobItemRow.status == JobItemStatus.PENDING,
        )
    )
    return count or 0
