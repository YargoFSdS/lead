"""Utilidades comuns às etapas: tabelas de R7 e orçamento de tempo de R56 (spec 03, plano T3-26)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.core.clock import FrozenClock
from app.domain.enums import CompanyDomainState, Step
from app.services.domain_discovery.step_common import (
    TimeBudget,
    add_counters,
    next_step_for,
    state_counter,
)

START = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("step", "state", "expected"),
    [
        (Step.DOMAIN_FREE, CompanyDomainState.CONFIRMED, Step.CONTACTS),
        (Step.DOMAIN_FREE, CompanyDomainState.FREE_EXHAUSTED, Step.DOMAIN_PAID),
        (Step.DOMAIN_FREE, CompanyDomainState.REVIEW_REQUIRED, Step.DOMAIN_PAID),
        (Step.DOMAIN_FREE, CompanyDomainState.NOT_FOUND, Step.DOMAIN_PAID),
        (Step.DOMAIN_FREE, CompanyDomainState.PENDING, Step.DOMAIN_PAID),
        (Step.DOMAIN_PAID, CompanyDomainState.CONFIRMED, Step.CONTACTS),
        (Step.DOMAIN_PAID, CompanyDomainState.REVIEW_REQUIRED, Step.VALIDATE_FREE),
        (Step.DOMAIN_PAID, CompanyDomainState.NOT_FOUND, Step.VALIDATE_FREE),
        (Step.DOMAIN_PAID, CompanyDomainState.FREE_EXHAUSTED, Step.VALIDATE_FREE),
        (Step.DOMAIN_PAID, CompanyDomainState.PENDING, Step.VALIDATE_FREE),
    ],
)
def test_next_step_follows_r7_table(step: Step, state: CompanyDomainState, expected: Step) -> None:
    assert next_step_for(step, state) is expected


@pytest.mark.parametrize(
    ("state", "counter"),
    [
        (CompanyDomainState.REVIEW_REQUIRED, "domain.review_required"),
        (CompanyDomainState.FREE_EXHAUSTED, "domain.free_exhausted"),
        (CompanyDomainState.NOT_FOUND, "domain.not_found"),
        (CompanyDomainState.CONFIRMED, None),
        (CompanyDomainState.PENDING, None),
    ],
)
def test_state_counter_names_the_state(state: CompanyDomainState, counter: str | None) -> None:
    assert state_counter(state) == counter


def test_time_budget_accepts_exactly_190_seconds() -> None:
    clock = FrozenClock(START)
    budget = TimeBudget(clock)
    clock.advance(190)
    assert budget.exceeded() is False


def test_time_budget_exceeded_after_190_1_seconds() -> None:
    clock = FrozenClock(START)
    budget = TimeBudget(clock)
    clock.advance(190.1)
    assert budget.exceeded() is True


def test_add_counters_sums_and_ignores_zero() -> None:
    total = {"a": 1}
    add_counters(total, {"a": 2, "b": 0, "c": 3})
    assert total == {"a": 3, "c": 3}
    assert "b" not in total
