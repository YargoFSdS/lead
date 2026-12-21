"""Privacidade em logs e hashes (R6 a R8): steps locais."""

from __future__ import annotations

from pytest_bdd import given, parsers, scenarios, then, when

scenarios("f0/privacidade_logs.feature")


@given(parsers.parse('o pepper "{pepper}"'))
def _given_1(pepper: str) -> None:
    raise NotImplementedError('F0-10: o pepper "{pepper}"')


@when(parsers.parse('o valor "{valor}" é mascarado'))
def _when_1(valor: str) -> None:
    raise NotImplementedError('F0-10: o valor "{valor}" é mascarado')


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
def _when_4(entrada: str) -> None:
    raise NotImplementedError('F0-10: a razão social "{entrada}" tem o CPF removido')


@when(parsers.parse('o hash do valor "{valor}" é calculado duas vezes'))
def _when_5(valor: str) -> None:
    raise NotImplementedError('F0-10: o hash do valor "{valor}" é calculado duas vezes')


@when(parsers.parse('o hash do valor "{valor}" é calculado com o pepper "{pepper}"'))
def _when_6(valor: str, pepper: str) -> None:
    raise NotImplementedError(
        'F0-10: o hash do valor "{valor}" é calculado com o pepper "{pepper}"'
    )


@then(parsers.parse('o valor mascarado é "{mascarado}"'))
def _then_1(mascarado: str) -> None:
    raise NotImplementedError('F0-10: o valor mascarado é "{mascarado}"')


@then(parsers.parse("o log é uma única linha de JSON válido"))
def _then_2() -> None:
    raise NotImplementedError("F0-11: o log é uma única linha de JSON válido")


@then(parsers.parse('a razão social resultante é "{saida}"'))
def _then_3(saida: str) -> None:
    raise NotImplementedError('F0-10: a razão social resultante é "{saida}"')


@then(parsers.parse("os dois hashes são iguais"))
def _then_4() -> None:
    raise NotImplementedError("F0-10: os dois hashes são iguais")


@then(parsers.parse("o hash tem 64 caracteres hexadecimais minúsculos"))
def _then_5() -> None:
    raise NotImplementedError("F0-10: o hash tem 64 caracteres hexadecimais minúsculos")


@then(parsers.parse('o hash não contém "{texto}"'))
def _then_6(texto: str) -> None:
    raise NotImplementedError('F0-10: o hash não contém "{texto}"')


@then(parsers.parse("o hash é diferente do calculado com o pepper original"))
def _then_7() -> None:
    raise NotImplementedError("F0-10: o hash é diferente do calculado com o pepper original")
