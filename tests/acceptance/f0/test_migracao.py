"""Migração e restrições do banco (R13 a R15): steps locais."""

from __future__ import annotations

from pytest_bdd import given, parsers, scenarios, then, when

scenarios("f0/migracao.feature")


@given(parsers.parse("um banco de migração vazio"))
def _given_1() -> None:
    raise NotImplementedError("F0-22: um banco de migração vazio")


@given(parsers.parse('um banco de migração na revisão "{revisao}"'))
def _given_2(revisao: str) -> None:
    raise NotImplementedError('F0-22: um banco de migração na revisão "{revisao}"')


@given(parsers.parse("um banco de migração que já subiu e desceu"))
def _given_3() -> None:
    raise NotImplementedError("F0-22: um banco de migração que já subiu e desceu")


@when(parsers.parse('a migração sobe até "{revisao}"'))
def _when_4(revisao: str) -> None:
    raise NotImplementedError('F0-22: a migração sobe até "{revisao}"')


@when(parsers.parse('a migração desce até "{revisao}"'))
def _when_5(revisao: str) -> None:
    raise NotImplementedError('F0-22: a migração desce até "{revisao}"')


@when(parsers.parse("os modelos ORM são comparados com o banco"))
def _when_6() -> None:
    raise NotImplementedError("F0-22: os modelos ORM são comparados com o banco")


@when(parsers.parse("os tipos enum do banco são listados"))
def _when_7() -> None:
    raise NotImplementedError("F0-22: os tipos enum do banco são listados")


@then(parsers.parse("existem exatamente as tabelas do modelo de dados:"))
def _then_8(datatable: list[list[str]]) -> None:
    raise NotImplementedError("F0-22: existem exatamente as tabelas do modelo de dados:")


@then(parsers.parse("não resta nenhuma tabela do projeto"))
def _then_9() -> None:
    raise NotImplementedError("F0-22: não resta nenhuma tabela do projeto")


@then(parsers.parse("não resta nenhum tipo enum do projeto"))
def _then_10() -> None:
    raise NotImplementedError("F0-22: não resta nenhum tipo enum do projeto")


@then(parsers.parse("existem {n:d} tabelas do projeto"))
def _then_11(n: int) -> None:
    raise NotImplementedError("F0-22: existem {n:d} tabelas do projeto")


@then(parsers.parse("nenhuma diferença é encontrada"))
def _then_12() -> None:
    raise NotImplementedError("F0-22: nenhuma diferença é encontrada")


@then(
    parsers.parse("cada tipo enum do banco tem exatamente os valores do enum Python correspondente")
)
def _then_13() -> None:
    raise NotImplementedError(
        "F0-22: cada tipo enum do banco tem exatamente os valores do enum Python correspondente"
    )


@when(parsers.parse('outra linha de empresa com CNPJ "{cnpj}" é inserida direto no banco'))
def _when_14(cnpj: str) -> None:
    raise NotImplementedError(
        'F0-26: outra linha de empresa com CNPJ "{cnpj}" é inserida direto no banco'
    )


@when(parsers.parse('um contato é inserido direto no banco com dono "{dono}"'))
def _when_15(dono: str) -> None:
    raise NotImplementedError('F0-26: um contato é inserido direto no banco com dono "{dono}"')


@when(parsers.parse('a operação inválida "{operacao}" é tentada direto no banco'))
def _when_16(operacao: str) -> None:
    raise NotImplementedError('F0-26: a operação inválida "{operacao}" é tentada direto no banco')


@then(parsers.parse("o banco recusa a operação por violação de restrição"))
def _then_17() -> None:
    raise NotImplementedError("F0-26: o banco recusa a operação por violação de restrição")
