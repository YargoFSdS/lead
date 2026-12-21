"""Pipeline de ponta a ponta com stubs (R12, R21 a R23, R28, R30, R32): steps locais."""

from __future__ import annotations

from pydantic import ValidationError
from pytest_bdd import given, parsers, scenarios, then, when

from app.domain.enums import StepOutcome
from app.domain.models import StepResult
from tests.acceptance.conftest import ScenarioState

scenarios("f0/pipeline_stubs.feature")


@given(parsers.parse('a etapa {step} fica sem saldo para a empresa "{nome}"'))
def _given_1(step: str, nome: str) -> None:
    raise NotImplementedError('F0-43: a etapa {step} fica sem saldo para a empresa "{nome}"')


@given(
    parsers.parse('a etapa {step} devolve DONE somando {n:d} em "{chave}" para a empresa "{nome}"')
)
def _given_2(step: str, n: int, chave: str, nome: str) -> None:
    raise NotImplementedError(
        'F0-43: a etapa {step} devolve DONE somando {n:d} em "{chave}" para a empresa "{nome}"'
    )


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
def _when_5() -> None:
    raise NotImplementedError("F0-44: o job é cancelado")


@then(parsers.parse("o cancelamento é aceito"))
def _then_6() -> None:
    raise NotImplementedError("F0-44: o cancelamento é aceito")


@then(parsers.parse("o cancelamento é recusado"))
def _then_7() -> None:
    raise NotImplementedError("F0-44: o cancelamento é recusado")
