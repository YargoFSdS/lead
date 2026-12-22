"""Orçamento (stub da Fase 0; T7 substitui). Spec 00, §5.9."""

from contextlib import AbstractAsyncContextManager
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.settings import Settings
from app.core.tariffs import Tariffs
from app.core.usage import Charge
from app.domain.ports import BudgetGate
from app.providers.fakes import FakeBudgetGate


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

    def charge(
        self, *, job_id: UUID | None, provider: str, operation: str, units: int = 1
    ) -> AbstractAsyncContextManager[Charge]:
        raise NotImplementedError("T7: PostgresBudgetGate.charge")

    async def remaining(self, job_id: UUID) -> Decimal:
        raise NotImplementedError("T7: PostgresBudgetGate.remaining")
