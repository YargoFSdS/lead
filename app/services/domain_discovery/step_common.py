"""Utilidades comuns às duas etapas (spec 03, R7, R56)."""

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.domain.enums import CompanyDomainState, Step
from app.services.domain_discovery.constants import STEP_TIME_BUDGET_SECONDS


def next_step_for(step: Step, state: CompanyDomainState) -> Step:
    raise NotImplementedError("T3: next_step_for")


def state_counter(state: CompanyDomainState) -> str | None:
    raise NotImplementedError("T3: state_counter")


async def finish_step(
    session: AsyncSession, company_id: UUID, step: Step, *, searched: bool, now: datetime
) -> CompanyDomainState:
    raise NotImplementedError("T3: finish_step")


class TimeBudget:
    def __init__(self, clock: Clock, *, seconds: float = STEP_TIME_BUDGET_SECONDS) -> None:
        self._clock = clock
        self._seconds = seconds

    def exceeded(self) -> bool:
        raise NotImplementedError("T3: TimeBudget.exceeded")


def add_counters(total: dict[str, int], more: Mapping[str, int]) -> None:
    raise NotImplementedError("T3: add_counters")
