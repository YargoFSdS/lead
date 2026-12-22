"""Orçamento (stub da Fase 0; T7 substitui). Spec 00, §5.9."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.errors import BudgetExceededError
from app.core.logging import get_logger
from app.core.settings import Settings
from app.core.tariffs import Tariffs
from app.core.usage import Charge, current_charge
from app.domain.ports import BudgetGate
from app.repositories import jobs as jobs_repo
from app.repositories import provider_usage as usage_repo
from app.repositories.types import ProviderUsageCreate

logger = get_logger(__name__)


def build_budget_gate(
    settings: Settings,
    *,
    session_factory: async_sessionmaker[AsyncSession],
    tariffs: Tariffs,
    clock: Clock,
) -> BudgetGate:
    return PostgresBudgetGate(session_factory=session_factory, tariffs=tariffs, clock=clock)


class PostgresBudgetGate:
    """Implementa `BudgetGate` com reserva no banco (R13, R14, R18, R23); a T7 escreve o corpo."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        tariffs: Tariffs,
        clock: Clock,
    ) -> None:
        self._session_factory = session_factory
        self._tariffs = tariffs
        self._clock = clock

    @asynccontextmanager
    async def charge(
        self, *, job_id: UUID | None, provider: str, operation: str, units: int = 1
    ) -> AsyncIterator[Charge]:
        if units < 1:
            raise ValueError("units deve ser pelo menos 1")
        now = self._clock.now()
        estimated = self._tariffs.cost(provider, operation, units, now.date())
        usage_id, cancelled = await self._open(job_id, provider, operation, units, estimated, now)
        logger.info(
            "budget.charged",
            extra={"provider": provider, "operation": operation, "cost": str(estimated)},
        )
        charge = Charge(
            provider=provider, operation=operation, units=units, estimated_cost_usd=estimated
        )
        if cancelled:  # cancelado durante a entrada: devolve a reserva e não entra no bloco
            await self._close(charge, job_id, usage_id, now.date(), failed=True)
            raise asyncio.CancelledError
        token = current_charge.set(charge)
        failed = False
        try:
            yield charge
        except BaseException:
            failed = True
            raise
        finally:
            current_charge.reset(token)
            await self._close(charge, job_id, usage_id, now.date(), failed=failed)

    async def _open(
        self,
        job_id: UUID | None,
        provider: str,
        operation: str,
        units: int,
        estimated: Decimal,
        now: datetime,
    ) -> tuple[UUID, bool]:
        """Reserva e registra o uso numa tarefa própria; devolve `(usage_id, cancelado)`."""
        task = asyncio.ensure_future(
            self._write_open(job_id, provider, operation, units, estimated, now)
        )
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
                if task.done():
                    break
        return task.result(), cancelled

    async def _write_open(
        self,
        job_id: UUID | None,
        provider: str,
        operation: str,
        units: int,
        estimated: Decimal,
        now: datetime,
    ) -> UUID:
        async with self._session_factory() as session:
            if job_id is not None and not await jobs_repo.reserve_budget(
                session, job_id, estimated
            ):
                await session.rollback()
                logger.warning(
                    "budget.denied",
                    extra={"provider": provider, "operation": operation, "cost": str(estimated)},
                )
                raise BudgetExceededError("sem saldo no orçamento do job")
            usage_id = await usage_repo.record_usage(
                session,
                ProviderUsageCreate(
                    job_id=job_id,
                    provider=provider,
                    operation=operation,
                    units=units,
                    estimated_cost_usd=estimated,
                ),
                now=now,
            )
            await session.commit()
        return usage_id

    async def _close(
        self, charge: Charge, job_id: UUID | None, usage_id: UUID, day: date, *, failed: bool
    ) -> None:
        """Liquida ou libera numa tarefa própria; cancelamentos só adiam o relançamento (R14)."""
        charge.settled = True  # antes de gravar: report tardio levanta RuntimeError
        reported = charge.reported
        if failed and not reported:
            units, actual, released = 0, Decimal(0), True
        else:
            released = False
            units = charge.actual_units if charge.actual_units is not None else charge.units
            if charge.actual_cost_usd is not None:
                actual = charge.actual_cost_usd
            elif charge.actual_units is not None:
                actual = self._tariffs.cost(charge.provider, charge.operation, units, day)
            else:
                actual = charge.estimated_cost_usd
        metadata: dict[str, str | int | float | bool] = {
            k: (str(v) if isinstance(v, Decimal) else v) for k, v in charge.metadata.items()
        }
        task = asyncio.ensure_future(
            self._write_close(
                job_id, usage_id, charge.estimated_cost_usd, units, actual, metadata, released
            )
        )
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
                if task.done():
                    break
        task.result()
        logger.info(
            "budget.released" if released else "budget.settled",
            extra={
                "provider": charge.provider,
                "operation": charge.operation,
                "cost": str(actual),
            },
        )
        if cancelled:
            raise asyncio.CancelledError

    async def _write_close(
        self,
        job_id: UUID | None,
        usage_id: UUID,
        estimated: Decimal,
        units: int,
        actual: Decimal,
        metadata: dict[str, str | int | float | bool],
        released: bool,
    ) -> None:
        async with self._session_factory() as session:
            if job_id is not None:
                if released:
                    await jobs_repo.release_budget(session, job_id, estimated)
                else:
                    await jobs_repo.settle_budget(
                        session, job_id, reserved=estimated, actual=actual
                    )
            await usage_repo.settle_usage(
                session,
                usage_id,
                units=units,
                actual_cost_usd=actual,
                metadata_minimized=metadata,
            )
            await session.commit()

    async def remaining(self, job_id: UUID) -> Decimal:
        async with self._session_factory() as session:
            job = await jobs_repo.get_job(session, job_id)
        if job is None:
            return Decimal("0")
        return max(Decimal("0"), job.budget_usd - job.spent_usd - job.reserved_usd)
