"""Pipeline de ponta a ponta com stubs (R12, R21 a R23, R28, R30, R32): steps locais."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BudgetExceededError
from app.domain.deps import Deps
from app.domain.enums import Step, StepOutcome
from app.domain.models import StepResult
from app.domain.pipeline import DEFAULT_NEXT
from app.domain.ports import StepHandler
from app.services._stub import PassThroughHandler
from app.wiring import build_handlers
from app.worker.job_state import cancel_job
from tests.acceptance.conftest import ScenarioState, stub_handler

scenarios("f0/pipeline_stubs.feature")


@pytest.fixture
def handlers(deps: Deps) -> dict[Step, StepHandler]:
    """Pipeline de stubs da F0: CONTACTS fica de passagem (o real é testado em acceptance/t4)."""
    todos = build_handlers(deps)
    todos[Step.CONTACTS] = PassThroughHandler(Step.CONTACTS)
    return todos


@given(parsers.parse('a etapa {step} fica sem saldo para a empresa "{nome}"'))
def _given_1(step: str, nome: str, ctx: ScenarioState, handlers: dict[Step, Any]) -> None:
    stub = stub_handler(Step[step], handlers)
    stub.set_error(BudgetExceededError(), company_id=ctx.companies[nome])


@given(
    parsers.parse('a etapa {step} devolve DONE somando {n:d} em "{chave}" para a empresa "{nome}"')
)
def _given_2(
    step: str, n: int, chave: str, nome: str, ctx: ScenarioState, handlers: dict[Step, Any]
) -> None:
    stub = stub_handler(Step[step], handlers)
    result = StepResult(
        outcome=StepOutcome.DONE, next_step=DEFAULT_NEXT[Step[step]], counters={chave: n}
    )
    stub.set_result(result, company_id=ctx.companies[nome])


@when(parsers.parse('um resultado de etapa é criado somando {n:d} em "{chave}"'))
def _when_3(ctx: ScenarioState, n: int, chave: str) -> None:
    try:
        ctx.result = StepResult(outcome=StepOutcome.DONE, counters={chave: n})
    except ValidationError as exc:
        ctx.error = exc


@then(parsers.parse("a criação do resultado é recusada"))
def _then_4(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, ValidationError)
    assert ctx.result is None


@when(parsers.parse("o job é cancelado"))
def _when_5(
    ctx: ScenarioState, deps: Deps, run: Callable[..., Any], db_session: AsyncSession
) -> None:
    run(db_session.flush())
    ctx.extra["cancel_accepted"] = run(cancel_job(deps, ctx.job_id))


@then(parsers.parse("o cancelamento é aceito"))
def _then_6(ctx: ScenarioState) -> None:
    assert ctx.extra["cancel_accepted"] is True


@then(parsers.parse("o cancelamento é recusado"))
def _then_7(ctx: ScenarioState) -> None:
    assert ctx.extra["cancel_accepted"] is False
