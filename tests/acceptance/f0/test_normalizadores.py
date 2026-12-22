"""Normalizadores (R1 a R5): steps locais."""

from __future__ import annotations

from pytest_bdd import parsers, scenarios, then, when

from app.core.normalize import (
    CnpjError,
    cnpj_is_head,
    cnpj_root,
    email_domain,
    is_free_email_domain,
    normalize_cnpj,
    normalize_email,
    normalize_fqdn,
    normalize_phone_br,
    registrable_domain,
)
from tests.acceptance.conftest import ScenarioState

scenarios("f0/normalizadores.feature")


@when(parsers.re(r'o CNPJ "(?P<entrada>[^"]*)" é normalizado'))
def _when_1(ctx: ScenarioState, entrada: str) -> None:
    try:
        ctx.extra["cnpj"] = normalize_cnpj(entrada)
    except CnpjError as exc:
        ctx.error = exc


@when(parsers.re(r'o endereço "(?P<entrada>[^"]*)" é normalizado como domínio'))
def _when_2(ctx: ScenarioState, entrada: str) -> None:
    ctx.extra["fqdn"] = normalize_fqdn(entrada)
    ctx.extra["registravel"] = registrable_domain(entrada)


@when(parsers.parse('o e-mail "{entrada}" é normalizado'))
def _when_3(ctx: ScenarioState, entrada: str) -> None:
    ctx.extra["email"] = normalize_email(entrada)


@when(parsers.parse('o domínio "{dominio}" é consultado na lista de provedores gratuitos'))
def _when_4(ctx: ScenarioState, dominio: str) -> None:
    ctx.extra["gratuito"] = is_free_email_domain(dominio)


@when(parsers.parse('o telefone "{entrada}" é normalizado'))
def _when_5(ctx: ScenarioState, entrada: str) -> None:
    ctx.extra["telefone"] = normalize_phone_br(entrada)


@then(parsers.parse('o CNPJ normalizado é "{normalizado}"'))
def _then_1(ctx: ScenarioState, normalizado: str) -> None:
    assert ctx.error is None
    assert ctx.extra["cnpj"] == normalizado


@then(parsers.parse('a raiz do CNPJ é "{raiz}"'))
def _then_2(ctx: ScenarioState, raiz: str) -> None:
    assert cnpj_root(ctx.extra["cnpj"]) == raiz


@then(parsers.parse("o CNPJ é de matriz: {matriz}"))
def _then_3(ctx: ScenarioState, matriz: str) -> None:
    assert cnpj_is_head(ctx.extra["cnpj"]) is (matriz == "sim")


@then(parsers.parse('o CNPJ é recusado com o motivo "{motivo}"'))
def _then_4(ctx: ScenarioState, motivo: str) -> None:
    assert isinstance(ctx.error, CnpjError)
    assert ctx.error.reason == motivo


@then(parsers.parse('o FQDN canônico é "{fqdn}"'))
def _then_5(ctx: ScenarioState, fqdn: str) -> None:
    assert ctx.extra["fqdn"] == fqdn


@then(parsers.parse('o domínio registrável é "{registravel}"'))
def _then_6(ctx: ScenarioState, registravel: str) -> None:
    assert ctx.extra["registravel"] == registravel


@then(parsers.parse("o endereço não é aceito como domínio"))
def _then_7(ctx: ScenarioState) -> None:
    assert ctx.extra["fqdn"] is None
    assert ctx.extra["registravel"] is None


@then(parsers.parse('o e-mail normalizado é "{normalizado}"'))
def _then_8(ctx: ScenarioState, normalizado: str) -> None:
    assert ctx.extra["email"] == normalizado


@then(parsers.parse('o domínio do e-mail é "{dominio}"'))
def _then_9(ctx: ScenarioState, dominio: str) -> None:
    assert ctx.extra["email"] is not None
    assert email_domain(ctx.extra["email"]) == dominio


@then(parsers.parse("o e-mail não é aceito"))
def _then_10(ctx: ScenarioState) -> None:
    assert ctx.extra["email"] is None


@then(parsers.parse("o domínio é de provedor gratuito: {gratuito}"))
def _then_11(ctx: ScenarioState, gratuito: str) -> None:
    assert ctx.extra["gratuito"] is (gratuito == "sim")


@then(parsers.parse('o telefone normalizado é "{e164}"'))
def _then_12(ctx: ScenarioState, e164: str) -> None:
    assert ctx.extra["telefone"] == e164


@then(parsers.parse("o telefone não é aceito"))
def _then_13(ctx: ScenarioState) -> None:
    assert ctx.extra["telefone"] is None
