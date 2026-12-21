"""Configuração, tarifas e isolamento de rede (R9, R10, R24, R25, R27): steps locais."""

from __future__ import annotations

from pytest_bdd import given, parsers, scenarios, then, when

scenarios("f0/configuracao.feature")


@given(parsers.parse("a configuração padrão do arquivo .env.example"))
def _given_1() -> None:
    raise NotImplementedError("F0-12: a configuração padrão do arquivo .env.example")


@given(parsers.re(r'a variável "(?P<nome>[^"]*)" igual a "(?P<valor>[^"]*)"'))
def _given_2(nome: str, valor: str) -> None:
    raise NotImplementedError('F0-12: a variável "(?P<nome>[^"]*)" igual a "(?P<valor>[^"]*)"')


@given(parsers.parse('o arquivo de tarifas "{caminho}"'))
def _given_3(caminho: str) -> None:
    raise NotImplementedError('F0-13: o arquivo de tarifas "{caminho}"')


@when(parsers.parse("as dependências são compostas"))
def _when_1() -> None:
    raise NotImplementedError("F0-40: as dependências são compostas")


@when(parsers.parse("a configuração é carregada"))
def _when_2() -> None:
    raise NotImplementedError("F0-12: a configuração é carregada")


@when(
    parsers.parse(
        'o custo de {quantidade:d} unidades de "{operacao}" do provedor "{provedor}" é calculado em "{data}"'  # noqa: E501
    )
)
def _when_3(quantidade: int, operacao: str, provedor: str, data: str) -> None:
    raise NotImplementedError(
        'F0-13: o custo de {quantidade:d} unidades de "{operacao}" do provedor "{provedor}" é calculado em "{data}"'  # noqa: E501
    )


@when(parsers.parse('um teste tenta abrir uma conexão TCP com "{host}" na porta {porta:d}'))
def _when_4(host: str, porta: int) -> None:
    raise NotImplementedError(
        'F0-12: um teste tenta abrir uma conexão TCP com "{host}" na porta {porta:d}'
    )


@when(parsers.parse('um teste tenta resolver o nome "{nome}" pelo DNS do sistema'))
def _when_5(nome: str) -> None:
    raise NotImplementedError('F0-12: um teste tenta resolver o nome "{nome}" pelo DNS do sistema')


@when(parsers.parse("os fakes são consultados sem nenhuma configuração de cenário"))
def _when_6() -> None:
    raise NotImplementedError("F0-36: os fakes são consultados sem nenhuma configuração de cenário")


@then(parsers.parse("o provedor de busca é o fake"))
def _then_1() -> None:
    raise NotImplementedError("F0-40: o provedor de busca é o fake")


@then(parsers.parse("o matcher é o fake"))
def _then_2() -> None:
    raise NotImplementedError("F0-40: o matcher é o fake")


@then(parsers.parse("o verificador de e-mail é o fake"))
def _then_3() -> None:
    raise NotImplementedError("F0-40: o verificador de e-mail é o fake")


@then(parsers.parse('a configuração é recusada com o erro "{codigo}"'))
def _then_4(codigo: str) -> None:
    raise NotImplementedError('F0-12: a configuração é recusada com o erro "{codigo}"')


@then(parsers.parse("a configuração é aceita"))
def _then_5() -> None:
    raise NotImplementedError("F0-12: a configuração é aceita")


@then(parsers.parse('a representação textual da configuração não contém "{texto}"'))
def _then_6(texto: str) -> None:
    raise NotImplementedError('F0-12: a representação textual da configuração não contém "{texto}"')


@then(parsers.parse('o custo calculado é "{valor}"'))
def _then_7(valor: str) -> None:
    raise NotImplementedError('F0-13: o custo calculado é "{valor}"')


@then(parsers.parse('o cálculo falha com o erro "{codigo}"'))
def _then_8(codigo: str) -> None:
    raise NotImplementedError('F0-13: o cálculo falha com o erro "{codigo}"')


@then(parsers.parse("a conexão é bloqueada pelo ambiente de teste"))
def _then_9() -> None:
    raise NotImplementedError("F0-12: a conexão é bloqueada pelo ambiente de teste")


@then(parsers.parse("a resolução é bloqueada pelo ambiente de teste"))
def _then_10() -> None:
    raise NotImplementedError("F0-12: a resolução é bloqueada pelo ambiente de teste")


@then(parsers.parse("a busca fake devolve {n:d} resultados"))
def _then_11(n: int) -> None:
    raise NotImplementedError("F0-36: a busca fake devolve {n:d} resultados")


@then(parsers.parse("o matcher fake devolve REVIEW_REQUIRED para todo candidato"))
def _then_12() -> None:
    raise NotImplementedError("F0-36: o matcher fake devolve REVIEW_REQUIRED para todo candidato")


@then(parsers.parse("o verificador fake devolve UNKNOWN"))
def _then_13() -> None:
    raise NotImplementedError("F0-36: o verificador fake devolve UNKNOWN")


@then(parsers.parse("cada fake registrou exatamente {n:d} chamada"))
def _then_14(n: int) -> None:
    raise NotImplementedError("F0-36: cada fake registrou exatamente {n:d} chamada")
