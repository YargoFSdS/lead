"""Configuração, tarifas e isolamento de rede (R9, R10, R24, R25, R27): steps locais."""

from __future__ import annotations

import socket
from datetime import date
from pathlib import Path

from pydantic import ValidationError
from pytest_bdd import given, parsers, scenarios, then, when
from pytest_socket import SocketBlockedError, SocketConnectBlockedError

from app.core.errors import AppError
from app.core.settings import Settings
from app.core.tariffs import load_tariffs
from tests.acceptance.conftest import ScenarioState

scenarios("f0/configuracao.feature")


@given(parsers.parse("a configuração padrão do arquivo .env.example"))
def _given_1(ctx: ScenarioState) -> None:
    env: dict[str, str] = {}
    for linha in Path(".env.example").read_text(encoding="utf-8").splitlines():
        if linha.strip() and not linha.startswith("#"):
            nome, _, valor = linha.partition("=")
            env[nome] = valor
    ctx.extra["env"] = env


@given(parsers.re(r'a variável "(?P<nome>[^"]*)" igual a "(?P<valor>[^"]*)"'))
def _given_2(ctx: ScenarioState, nome: str, valor: str) -> None:
    ctx.extra.setdefault("env", {})[nome] = valor


@given(parsers.parse('o arquivo de tarifas "{caminho}"'))
def _given_3(ctx: ScenarioState, caminho: str) -> None:
    ctx.extra["tariffs"] = load_tariffs(Path("tests/fixtures") / caminho)


@when(parsers.parse("as dependências são compostas"))
def _when_1() -> None:
    raise NotImplementedError("F0-40: as dependências são compostas")


@when(parsers.parse("a configuração é carregada"))
def _when_2(ctx: ScenarioState) -> None:
    env = {nome.lower(): valor for nome, valor in ctx.extra.get("env", {}).items()}
    try:
        ctx.result = Settings(_env_file=None, **env)
    except ValidationError as erro:
        ctx.error = erro


@when(
    parsers.parse(
        'o custo de {quantidade:d} unidades de "{operacao}" do provedor "{provedor}" é calculado em "{data}"'  # noqa: E501
    )
)
def _when_3(ctx: ScenarioState, quantidade: int, operacao: str, provedor: str, data: str) -> None:
    try:
        ctx.result = ctx.extra["tariffs"].cost(
            provedor, operacao, quantidade, date.fromisoformat(data)
        )
    except AppError as erro:
        ctx.error = erro


@when(parsers.parse('um teste tenta abrir uma conexão TCP com "{host}" na porta {porta:d}'))
def _when_4(ctx: ScenarioState, host: str, porta: int) -> None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.connect((host, porta))
    except (SocketBlockedError, SocketConnectBlockedError) as erro:
        ctx.error = erro


@when(parsers.parse('um teste tenta resolver o nome "{nome}" pelo DNS do sistema'))
def _when_5(ctx: ScenarioState, nome: str) -> None:
    try:
        socket.getaddrinfo(nome, 80)
    except SocketBlockedError as erro:
        ctx.error = erro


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
def _then_4(ctx: ScenarioState, codigo: str) -> None:
    assert isinstance(ctx.error, ValidationError)
    assert codigo in str(ctx.error)


@then(parsers.parse("a configuração é aceita"))
def _then_5(ctx: ScenarioState) -> None:
    assert ctx.error is None
    assert isinstance(ctx.result, Settings)


@then(parsers.parse('a representação textual da configuração não contém "{texto}"'))
def _then_6(ctx: ScenarioState, texto: str) -> None:
    assert isinstance(ctx.result, Settings)
    assert texto not in repr(ctx.result)
    assert texto not in str(ctx.result)


@then(parsers.parse('o custo calculado é "{valor}"'))
def _then_7(ctx: ScenarioState, valor: str) -> None:
    assert ctx.error is None
    assert str(ctx.result) == valor


@then(parsers.parse('o cálculo falha com o erro "{codigo}"'))
def _then_8(ctx: ScenarioState, codigo: str) -> None:
    assert isinstance(ctx.error, AppError)
    assert ctx.error.code == codigo


@then(parsers.parse("a conexão é bloqueada pelo ambiente de teste"))
def _then_9(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, (SocketBlockedError, SocketConnectBlockedError))


@then(parsers.parse("a resolução é bloqueada pelo ambiente de teste"))
def _then_10(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, SocketBlockedError)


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
