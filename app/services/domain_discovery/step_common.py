"""Utilidades comuns às duas etapas (spec 03, R7, R56)."""

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.domain.enums import CompanyDomainState, Step
from app.repositories import companies, company_domains
from app.services.domain_discovery import queries
from app.services.domain_discovery.constants import STEP_TIME_BUDGET_SECONDS

_STATE_COUNTERS: dict[CompanyDomainState, str] = {
    CompanyDomainState.REVIEW_REQUIRED: "domain.review_required",
    CompanyDomainState.FREE_EXHAUSTED: "domain.free_exhausted",
    CompanyDomainState.NOT_FOUND: "domain.not_found",
}


def next_step_for(step: Step, state: CompanyDomainState) -> Step:
    """R7, tabela do `next_step`. `PENDING` conta como `FREE_EXHAUSTED`."""
    if step is Step.DOMAIN_FREE:
        return Step.CONTACTS if state is CompanyDomainState.CONFIRMED else Step.DOMAIN_PAID
    if step is Step.DOMAIN_PAID:
        return Step.CONTACTS if state is CompanyDomainState.CONFIRMED else Step.VALIDATE_FREE
    raise ValueError(f"etapa sem próximo passo de domínio: {step}")


def state_counter(state: CompanyDomainState) -> str | None:
    return _STATE_COUNTERS.get(state)


async def finish_step(
    session: AsyncSession, company_id: UUID, step: Step, *, searched: bool, now: datetime
) -> CompanyDomainState:
    """R7 (passos 1 e 2) e R37: grava o estado da etapa numa transação."""
    state = await company_domains.recompute_company_domain_state(session, company_id, now=now)
    if searched:
        await companies.mark_searched(session, company_id, now=now)
    has_confirmed, has_review = await queries.link_status_summary(session, company_id)
    if has_confirmed or has_review:
        return state
    if step is Step.DOMAIN_PAID and searched:
        target = CompanyDomainState.NOT_FOUND
    else:
        target = CompanyDomainState.FREE_EXHAUSTED
    if await companies.set_domain_state(session, company_id, target, now=now):
        return target
    return state


class TimeBudget:
    """R56: o orçamento começa quando o handler é criado."""

    def __init__(self, clock: Clock, *, seconds: float = STEP_TIME_BUDGET_SECONDS) -> None:
        self._clock = clock
        self._seconds = seconds
        self._started = clock.monotonic()

    def exceeded(self) -> bool:
        return self._clock.monotonic() - self._started > self._seconds


def add_counters(total: dict[str, int], more: Mapping[str, int]) -> None:
    for name, value in more.items():
        if value:
            total[name] = total.get(name, 0) + value
