"""Orçamento (stub da Fase 0; T7 substitui). Spec 00, §5.9."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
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
from app.providers.fakes import FakeBudgetGate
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
    return FakeBudgetGate(tariffs, clock, limit_usd=Decimal("0"))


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
            await usage_repo.record_usage(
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
        logger.info(
            "budget.charged",
            extra={"provider": provider, "operation": operation, "cost": str(estimated)},
        )
        charge = Charge(
            provider=provider, operation=operation, units=units, estimated_cost_usd=estimated
        )
        token = current_charge.set(charge)
        try:
            yield charge
        finally:
            current_charge.reset(token)  # a liquidação vem na T7-18

    async def remaining(self, job_id: UUID) -> Decimal:
        async with self._session_factory() as session:
            job = await jobs_repo.get_job(session, job_id)
        if job is None:
            return Decimal("0")
        return max(Decimal("0"), job.budget_usd - job.spent_usd - job.reserved_usd)
