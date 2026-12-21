"""Orçamento (stub da Fase 0; T7 substitui). Spec 00, §5.9."""

from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.settings import Settings
from app.core.tariffs import Tariffs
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
