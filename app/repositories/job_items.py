"""Repositório da fila de itens do job (spec 00 §5.7, `job_items.py`; R19, R29).

A reserva usa `FOR UPDATE OF job_items SKIP LOCKED`; o token de posse é o próprio `locked_until`.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.domain.constants import (
    JOB_ITEM_LEASE_SECONDS,
    JOB_ITEM_MAX_ATTEMPTS,
    PAID_STEPS,
    STEP_PRIORITY,
)
from app.domain.enums import JobItemStatus, JobStatus, Step
from app.domain.models import JobOptions
from app.repositories.jobs import increment_counters
from app.repositories.models import JobItemRow, JobRow
from app.repositories.types import ClaimedItem

logger = get_logger(__name__)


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


def _claimed(row: Any, options: JobOptions, locked_until: datetime) -> ClaimedItem:
    return ClaimedItem(
        id=row.id,
        job_id=row.job_id,
        company_id=row.company_id,
        step=row.step,
        attempt=row.attempt_count,
        options=options,
        locked_until=locked_until,
    )


async def _job_options(session: AsyncSession, job_ids: set[UUID]) -> dict[UUID, JobOptions | None]:
    """`options` de cada job; `None` quando a linha não valida (um job ruim não trava os outros)."""
    if not job_ids:
        return {}
    result = await session.execute(select(JobRow.id, JobRow.options).where(JobRow.id.in_(job_ids)))
    parsed: dict[UUID, JobOptions | None] = {}
    for job_id, raw in result.all():
        try:
            parsed[job_id] = JobOptions.model_validate(raw)
        except ValidationError:
            parsed[job_id] = None
            logger.error("job_items.options_invalid", extra={"job_id": str(job_id)})
    return parsed


async def _fail_invalid_options(session: AsyncSession, rows: Sequence[Any], now: datetime) -> None:
    """Job com `options` inválidas: todos os itens abertos dele viram `FAILED/UNEXPECTED`.

    Uma instrução por job (não uma por página de `claim_items`), para a fila não varrer milhares de
    itens de um job ruim um a um. Abertos = `PENDING`, `RUNNING` com a posse vencida e os que esta
    chamada acabou de reservar. Soma `worker.job_errors` (falha de coordenação do job).
    """
    claimed_ids = [row.id for row in rows]
    for job_id in sorted({row.job_id for row in rows}):
        # `SKIP LOCKED`: item travado por outro worker será falhado por ele; esperar aqui daria
        # impasse entre dois workers com lotes cruzados (revisão final 5)
        lockable = (
            select(JobItemRow.id)
            .where(
                JobItemRow.job_id == job_id,
                or_(_open_items(now), JobItemRow.id.in_(claimed_ids)),
            )
            .with_for_update(skip_locked=True)
        )
        await session.execute(
            update(JobItemRow)
            .where(JobItemRow.id.in_(lockable))
            .values(
                status=JobItemStatus.FAILED,
                error_code="UNEXPECTED",
                locked_until=None,
                next_retry_at=None,
                updated_at=now,
            )
        )
        await increment_counters(session, job_id, {"worker.job_errors": 1})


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
    """Reserva até `limit` itens (R19); quem chama confirma a transação logo em seguida.

    Item de job com `options` inválidas vira `FAILED/UNEXPECTED` aqui e não é devolvido; se a
    página inteira era assim, busca a seguinte, para a fila não parecer vazia.
    """
    if limit <= 0:
        return []
    while True:
        picked, claimed = await _claim_page(
            session,
            now=now,
            limit=limit,
            job_id=job_id,
            allow_paid=allow_paid,
            lease_seconds=lease_seconds,
            max_attempts=max_attempts,
        )
        if claimed or picked == 0:
            return claimed


async def _claim_page(
    session: AsyncSession,
    *,
    now: datetime,
    limit: int,
    job_id: UUID | None,
    allow_paid: bool,
    lease_seconds: int,
    max_attempts: int,
) -> tuple[int, list[ClaimedItem]]:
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
        return 0, []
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
    invalid = [row for row in ordered if options[row.job_id] is None]
    if invalid:
        await _fail_invalid_options(session, invalid, now)
    claimed = [
        _claimed(row, opts, locked_until)
        for row in ordered
        if (opts := options[row.job_id]) is not None
    ]
    return len(ids), claimed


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
    return [
        _claimed(row, opts, row.locked_until)
        for row in found
        if (opts := options[row.job_id]) is not None
    ]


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


ERROR_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")  # spec §5.1.3
_BUDGET_ERROR_CODE = "BUDGET_EXCEEDED"


async def _lock_job_status(session: AsyncSession, job_id: UUID) -> JobStatus | None:
    """Lê o status do job com `FOR NO KEY UPDATE` (V07): serializa com `set_job_status`.

    Não pode ser `FOR SHARE`: o `UPDATE` de contadores que vem depois, na mesma transação, entraria
    em impasse com outra transação do mesmo job que já tomou a trava compartilhada.
    """
    return await session.scalar(
        select(JobRow.status).where(JobRow.id == job_id).with_for_update(key_share=True)
    )


async def _finish_owned(session: AsyncSession, item: ClaimedItem, **values: Any) -> bool:
    """Grava o desfecho só se o token de posse ainda vale (R29); `False` = posse perdida."""
    result = await session.execute(
        update(JobItemRow)
        .where(
            JobItemRow.id == item.id,
            JobItemRow.status == JobItemStatus.RUNNING,
            JobItemRow.locked_until == item.locked_until,
        )
        .values(locked_until=None, **values)
        .returning(JobItemRow.id)
    )
    return result.first() is not None


async def complete_item(
    session: AsyncSession,
    item: ClaimedItem,
    *,
    status: JobItemStatus,
    now: datetime,
    next_step: Step | None = None,
    counters: Mapping[str, int] | None = None,
) -> bool:
    """Conclui (`DONE`/`SKIPPED`), soma contadores e cria a etapa seguinte, de uma vez (R29)."""
    if status not in (JobItemStatus.DONE, JobItemStatus.SKIPPED):
        raise ValueError(f"complete_item aceita só DONE ou SKIPPED, recebeu {status}")
    job_status = await _lock_job_status(session, item.job_id)  # primeiro o job, depois o item
    if not await _finish_owned(session, item, status=status, error_code=None, updated_at=now):
        return False
    if counters:
        await increment_counters(session, item.job_id, counters)
    if next_step is not None and job_status in (JobStatus.RUNNING, JobStatus.PAUSED_BUDGET):
        parked = job_status == JobStatus.PAUSED_BUDGET and next_step in PAID_STEPS
        await session.execute(
            insert(JobItemRow)
            .values(
                id=uuid.uuid4(),
                job_id=item.job_id,
                company_id=item.company_id,
                step=next_step,
                status=JobItemStatus.WAITING_BUDGET if parked else JobItemStatus.PENDING,
                priority=STEP_PRIORITY[next_step],
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["job_id", "company_id", "step"])
        )
    return True


async def fail_item(
    session: AsyncSession,
    item: ClaimedItem,
    *,
    error_code: str,
    now: datetime,
    counters: Mapping[str, int] | None = None,
) -> bool:
    """Item vira `FAILED` com o código; soma contadores (R29)."""
    if not ERROR_CODE_RE.fullmatch(error_code):
        raise ValueError("error_code fora do padrão ^[A-Z][A-Z0-9_]{0,63}$")
    if not await _finish_owned(
        session, item, status=JobItemStatus.FAILED, error_code=error_code, updated_at=now
    ):
        return False
    if counters:
        await increment_counters(session, item.job_id, counters)
    return True


async def mark_waiting_budget(
    session: AsyncSession,
    item: ClaimedItem,
    *,
    now: datetime,
    counters: Mapping[str, int] | None = None,
) -> bool:
    """Item vira `WAITING_BUDGET` (terminal; a tentativa não é devolvida).

    Com o job fora de {RUNNING, PAUSED_BUDGET} (cancelado no meio da etapa) o item vira
    `CANCELLED` e `counters` não é somado: a negação não aconteceu num job vivo.
    """
    job_status = await _lock_job_status(session, item.job_id)  # primeiro o job, depois o item
    if job_status not in (JobStatus.RUNNING, JobStatus.PAUSED_BUDGET):
        return await _finish_owned(
            session, item, status=JobItemStatus.CANCELLED, error_code=None, updated_at=now
        )
    if not await _finish_owned(
        session,
        item,
        status=JobItemStatus.WAITING_BUDGET,
        error_code=_BUDGET_ERROR_CODE,
        updated_at=now,
    ):
        return False
    if counters:
        await increment_counters(session, item.job_id, counters)
    return True


async def schedule_retry(
    session: AsyncSession,
    item: ClaimedItem,
    *,
    next_retry_at: datetime | None,
    error_code: str | None,
    now: datetime,
    refund_attempt: bool = False,
    counters: Mapping[str, int] | None = None,
) -> bool:
    """Devolve o item à fila segundo o estado do job (R33, V07); posse perdida → `False`.

    A primeira linha que casa: job fora de {RUNNING, PAUSED_BUDGET} → `CANCELLED`; etapa paga
    em job pausado → `WAITING_BUDGET`; senão `PENDING` com `next_retry_at`. Nunca cria etapa.
    """
    job_status = await _lock_job_status(session, item.job_id)  # primeiro o job, depois o item
    status: JobItemStatus
    retry_at: datetime | None
    if job_status not in (JobStatus.RUNNING, JobStatus.PAUSED_BUDGET):
        status, retry_at = JobItemStatus.CANCELLED, None
    elif job_status == JobStatus.PAUSED_BUDGET and item.step in PAID_STEPS:
        status, retry_at = JobItemStatus.WAITING_BUDGET, None
    else:
        status, retry_at = JobItemStatus.PENDING, next_retry_at
    values: dict[str, Any] = {
        "status": status,
        "next_retry_at": retry_at,
        "error_code": error_code,
        "updated_at": now,
    }
    if refund_attempt:
        values["attempt_count"] = JobItemRow.attempt_count - 1
    if not await _finish_owned(session, item, **values):
        return False
    if counters:
        await increment_counters(session, item.job_id, counters)
    return True


def _open_items(now: datetime) -> Any:
    """Item aberto (V06): `PENDING` ou `RUNNING` com a posse vencida."""
    return or_(
        JobItemRow.status == JobItemStatus.PENDING,
        and_(JobItemRow.status == JobItemStatus.RUNNING, JobItemRow.locked_until < now),
    )


async def _close_open_items(
    session: AsyncSession,
    job_id: UUID | None,
    *,
    now: datetime,
    status: JobItemStatus,
    job_filter: Any,
    paid_only: bool,
) -> int:
    stmt = (
        update(JobItemRow)
        .where(_open_items(now))
        .values(status=status, locked_until=None, next_retry_at=None, updated_at=now)
        .returning(JobItemRow.id)
    )
    if paid_only:
        stmt = stmt.where(JobItemRow.step.in_(PAID_STEPS))
    if job_id is not None:
        stmt = stmt.where(JobItemRow.job_id == job_id)
    else:
        stmt = stmt.where(JobItemRow.job_id == JobRow.id, job_filter)
    return len((await session.execute(stmt)).all())


async def park_paid_items(session: AsyncSession, job_id: UUID | None, *, now: datetime) -> int:
    """Itens pagos abertos → `WAITING_BUDGET`; `job_id=None` varre todo job `PAUSED_BUDGET`."""
    return await _close_open_items(
        session,
        job_id,
        now=now,
        status=JobItemStatus.WAITING_BUDGET,
        job_filter=JobRow.status == JobStatus.PAUSED_BUDGET,
        paid_only=True,
    )


async def cancel_open_items(session: AsyncSession, job_id: UUID | None, *, now: datetime) -> int:
    """Itens abertos → `CANCELLED`; `job_id=None` varre todo job fora de RUNNING/PAUSED_BUDGET."""
    return await _close_open_items(
        session,
        job_id,
        now=now,
        status=JobItemStatus.CANCELLED,
        job_filter=JobRow.status.not_in([JobStatus.RUNNING, JobStatus.PAUSED_BUDGET]),
        paid_only=False,
    )


async def has_open_free_items(session: AsyncSession, job_id: UUID) -> bool:
    """Existe item `PENDING` ou `RUNNING` de etapa gratuita (leitura auxiliar)."""
    found = await session.scalar(
        select(JobItemRow.id)
        .where(
            JobItemRow.job_id == job_id,
            JobItemRow.status.in_([JobItemStatus.PENDING, JobItemStatus.RUNNING]),
            JobItemRow.step.not_in(PAID_STEPS),
        )
        .limit(1)
    )
    return found is not None
