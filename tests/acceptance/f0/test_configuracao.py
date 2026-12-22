"""Configuração, tarifas e isolamento de rede (R9, R10, R24, R25, R27): steps locais."""

from __future__ import annotations

import asyncio
import socket
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError
from pytest_bdd import given, parsers, scenarios, then, when
from pytest_socket import (
    SocketBlockedError,
    SocketConnectBlockedError,
    disable_socket,
    enable_socket,
)

from app.core.errors import AppError
from app.core.settings import Settings
from app.core.tariffs import load_tariffs
from app.core.usage import Charge, MetadataValue, current_charge, report_usage
from app.domain.enums import DomainLinkKind, DomainSource, EmailCheckStatus, MatchDecision
from app.domain.models import CandidateDossier, CompanyIdentity
from app.providers.fakes import FakeCompanyMatcher, FakeEmailVerifier, FakeSearchProvider
from app.wiring import build_deps
from tests.acceptance.conftest import ScenarioState
from tests.conftest import allowed_network_hosts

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
def _when_1(ctx: ScenarioState) -> None:
    env = {nome.lower(): valor for nome, valor in ctx.extra.get("env", {}).items()}
    ctx.result = build_deps(Settings(_env_file=None, **env))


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
def _when_6(ctx: ScenarioState) -> None:
    async def consultar() -> None:
        busca, matcher, verificador = (
            FakeSearchProvider(),
            FakeCompanyMatcher(),
            FakeEmailVerifier(),
        )
        candidato = CandidateDossier(
            candidate_id="dom_001",
            fqdn="a.example",
            registrable_domain="a.example",
            kind=DomainLinkKind.WEBSITE,
            source=DomainSource.SEARCH,
        )
        empresa = CompanyIdentity(company_id=uuid4(), cnpj="12345678000195", cnpj_root="12345678")
        ctx.extra["fakes"] = (busca, matcher, verificador)
        ctx.extra["busca"] = await busca.search("empresa")
        ctx.extra["match"] = await matcher.match(empresa, [candidato])
        ctx.extra["verificacao"] = await verificador.verify("a@b.example")

    asyncio.run(consultar())


@then(parsers.parse("o provedor de busca é o fake"))
def _then_1(ctx: ScenarioState) -> None:
    assert isinstance(ctx.result.search, FakeSearchProvider)


@then(parsers.parse("o matcher é o fake"))
def _then_2(ctx: ScenarioState) -> None:
    assert isinstance(ctx.result.matcher, FakeCompanyMatcher)


@then(parsers.parse("o verificador de e-mail é o fake"))
def _then_3(ctx: ScenarioState) -> None:
    assert isinstance(ctx.result.email_verifier, FakeEmailVerifier)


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
def _then_11(ctx: ScenarioState, n: int) -> None:
    assert len(ctx.extra["busca"]) == n


@then(parsers.parse("o matcher fake devolve REVIEW_REQUIRED para todo candidato"))
def _then_12(ctx: ScenarioState) -> None:
    assert ctx.extra["match"]
    assert all(r.decision is MatchDecision.REVIEW_REQUIRED for r in ctx.extra["match"])


@then(parsers.parse("o verificador fake devolve UNKNOWN"))
def _then_13(ctx: ScenarioState) -> None:
    assert ctx.extra["verificacao"].status is EmailCheckStatus.UNKNOWN


@then(parsers.parse("cada fake registrou exatamente {n:d} chamada"))
def _then_14(ctx: ScenarioState, n: int) -> None:
    busca, matcher, verificador = ctx.extra["fakes"]
    assert (len(busca.calls), len(matcher.calls), len(verificador.calls)) == (n, n, n)


@given(parsers.parse('uma cobrança aberta do provedor "{provedor}" para a operação "{operacao}"'))
def _given_4(ctx: ScenarioState, provedor: str, operacao: str) -> None:
    ctx.extra["charge"] = Charge(provedor, operacao, 1, Decimal("0.005"))


def _informar(
    ctx: ScenarioState,
    *,
    units: int | None = None,
    metadata: dict[str, MetadataValue] | None = None,
) -> None:
    token = current_charge.set(ctx.extra["charge"])
    try:
        report_usage(units=units, metadata=metadata)
    except (ValueError, RuntimeError) as erro:
        ctx.error = erro
    finally:
        current_charge.reset(token)


@when(parsers.parse("o consumo de {unidades:d} unidades com http_status {status:d} é informado"))
def _when_7(ctx: ScenarioState, unidades: int, status: int) -> None:
    _informar(ctx, units=unidades, metadata={"http_status": status})


@when(parsers.parse("a cobrança é liquidada"))
def _when_8(ctx: ScenarioState) -> None:
    ctx.extra["charge"].settled = True


@when(parsers.parse('o metadado "{chave}" com valor "{valor}" é informado'))
def _when_9(ctx: ScenarioState, chave: str, valor: str) -> None:
    _informar(ctx, metadata={chave: valor})


@when(
    parsers.parse(
        'um teste com banco liberado tenta enviar um datagrama UDP para "{host}" na porta {porta:d}'
    )
)
def _when_10(ctx: ScenarioState, host: str, porta: int) -> None:
    """Reabre sockets só aqui; o `sendto` real é trocado por um sentinela que nunca envia."""
    alcancou_a_rede: list[bool] = []

    def sentinela(self: socket.socket, *args: object) -> int:
        alcancou_a_rede.append(True)
        return 0

    original = socket.socket.sendto
    enable_socket()
    try:
        socket.socket.sendto = sentinela  # type: ignore[assignment,method-assign]
        with allowed_network_hosts(set()), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                s.sendto(b"x", (host, porta))
            except SocketBlockedError as erro:
                ctx.error = erro
    finally:
        socket.socket.sendto = original  # type: ignore[method-assign]
        disable_socket(allow_unix_socket=True)
    assert not alcancou_a_rede, "o datagrama passou pela guarda"


@then(parsers.parse("o consumo registrado é de {unidades:d} unidades"))
def _then_15(ctx: ScenarioState, unidades: int) -> None:
    assert ctx.extra["charge"].actual_units == unidades


@then(parsers.parse('o metadado "{chave}" registrado é {valor:d}'))
def _then_16(ctx: ScenarioState, chave: str, valor: int) -> None:
    assert ctx.extra["charge"].metadata[chave] == valor


@then(parsers.parse("o informe é recusado"))
def _then_17(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, (ValueError, RuntimeError))


@then(parsers.parse('a mensagem do erro não contém "{texto}"'))
def _then_18(ctx: ScenarioState, texto: str) -> None:
    assert texto not in str(ctx.error)


@then(parsers.parse("o envio é bloqueado pelo ambiente de teste"))
def _then_19(ctx: ScenarioState) -> None:
    assert isinstance(ctx.error, SocketBlockedError)
