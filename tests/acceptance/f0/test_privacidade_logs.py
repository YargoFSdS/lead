"""Privacidade em logs e hashes (R6 a R8): steps locais."""

from __future__ import annotations

import re

from pytest_bdd import given, parsers, scenarios, then, when

from app.core.hashing import value_hash
from app.core.logging import mask
from app.core.normalize import strip_cpf
from tests.acceptance.conftest import ScenarioState

scenarios("f0/privacidade_logs.feature")


@given(parsers.parse('o pepper "{pepper}"'))
def _given_1(ctx: ScenarioState, pepper: str) -> None:
    ctx.extra["pepper"] = pepper.encode("utf-8")


@when(parsers.parse('o valor "{valor}" é mascarado'))
def _when_1(ctx: ScenarioState, valor: str) -> None:
    ctx.extra["mascarado"] = mask(valor)


@when(
    parsers.parse('o sistema loga a mensagem "{mensagem}" com o campo "{campo}" igual a "{valor}"')
)
def _when_2(mensagem: str, campo: str, valor: str) -> None:
    raise NotImplementedError(
        'F0-11: o sistema loga a mensagem "{mensagem}" com o campo "{campo}" igual a "{valor}"'
    )


@when(parsers.parse('o sistema loga a mensagem "{mensagem}"'))
def _when_3(mensagem: str) -> None:
    raise NotImplementedError('F0-11: o sistema loga a mensagem "{mensagem}"')


@when(parsers.parse('a razão social "{entrada}" tem o CPF removido'))
def _when_4(ctx: ScenarioState, entrada: str) -> None:
    ctx.extra["razao"] = strip_cpf(entrada)


@when(parsers.parse('o hash do valor "{valor}" é calculado duas vezes'))
def _when_5(ctx: ScenarioState, valor: str) -> None:
    pepper = ctx.extra["pepper"]
    ctx.extra["hash"] = value_hash(valor, pepper)
    ctx.extra["hash2"] = value_hash(valor, pepper)


@when(parsers.parse('o hash do valor "{valor}" é calculado com o pepper "{pepper}"'))
def _when_6(ctx: ScenarioState, valor: str, pepper: str) -> None:
    ctx.extra["hash"] = value_hash(valor, ctx.extra["pepper"])
    ctx.extra["hash_outro"] = value_hash(valor, pepper.encode("utf-8"))


@then(parsers.parse('o valor mascarado é "{mascarado}"'))
def _then_1(ctx: ScenarioState, mascarado: str) -> None:
    assert ctx.extra["mascarado"] == mascarado


@then(parsers.parse("o log é uma única linha de JSON válido"))
def _then_2() -> None:
    raise NotImplementedError("F0-11: o log é uma única linha de JSON válido")


@then(parsers.parse('a razão social resultante é "{saida}"'))
def _then_3(ctx: ScenarioState, saida: str) -> None:
    assert ctx.extra["razao"] == saida


@then(parsers.parse("os dois hashes são iguais"))
def _then_4(ctx: ScenarioState) -> None:
    assert ctx.extra["hash"] == ctx.extra["hash2"]


@then(parsers.parse("o hash tem 64 caracteres hexadecimais minúsculos"))
def _then_5(ctx: ScenarioState) -> None:
    assert re.fullmatch(r"[0-9a-f]{64}", ctx.extra["hash"])


@then(parsers.parse('o hash não contém "{texto}"'))
def _then_6(ctx: ScenarioState, texto: str) -> None:
    assert texto not in ctx.extra["hash"]


@then(parsers.parse("o hash é diferente do calculado com o pepper original"))
def _then_7(ctx: ScenarioState) -> None:
    assert ctx.extra["hash"] != ctx.extra["hash_outro"]
