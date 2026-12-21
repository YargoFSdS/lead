"""Pipeline de ponta a ponta com stubs (R12, R21 a R23, R28, R30, R32): steps locais."""

from __future__ import annotations

from pytest_bdd import given, parsers, scenarios, then, when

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
def _when_3(n: int, chave: str) -> None:
    raise NotImplementedError('F0-17: um resultado de etapa é criado somando {n:d} em "{chave}"')


@then(parsers.parse("a criação do resultado é recusada"))
def _then_4() -> None:
    raise NotImplementedError("F0-17: a criação do resultado é recusada")


@when(parsers.parse("o job é cancelado"))
def _when_5() -> None:
    raise NotImplementedError("F0-44: o job é cancelado")


@then(parsers.parse("o cancelamento é aceito"))
def _then_6() -> None:
    raise NotImplementedError("F0-44: o cancelamento é aceito")


@then(parsers.parse("o cancelamento é recusado"))
def _then_7() -> None:
    raise NotImplementedError("F0-44: o cancelamento é recusado")
