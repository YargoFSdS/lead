"""Steps do resolvedor DNS (spec 06 §7.1, R1 a R6). Ativados na T6-01, vermelhos até a T6-03."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import dns.resolver
import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from app.domain.constants import DNS_LIFETIME_SECONDS, DNS_TIMEOUT_SECONDS
from app.providers.dns.dnspython_resolver import DnspythonResolver
from tests.fixtures.t6.dns_double import ScriptedResolver

scenarios("t6/resolvedor_dns.feature")

_FALHAS: dict[str, Callable[[], Exception]] = {
    "SERVFAIL": dns.resolver.NoNameservers,
    "tempo esgotado": dns.resolver.LifetimeTimeout,
    "nenhum servidor disponível": dns.resolver.NoNameservers,
}


def _nome_da_consulta(qname: str) -> str:
    return qname.rstrip(".").lower()


@pytest.fixture
def dns_duble() -> ScriptedResolver:
    return ScriptedResolver()


@pytest.fixture
def resolvedor(dns_duble: ScriptedResolver) -> DnspythonResolver:
    return DnspythonResolver(
        timeout_seconds=DNS_TIMEOUT_SECONDS,
        lifetime_seconds=DNS_LIFETIME_SECONDS,
        resolver=dns_duble,
    )


@pytest.fixture
def estado() -> dict[str, Any]:
    return {}


# --- Dado ---------------------------------------------------------------------------------------


@given(
    parsers.re(
        r'que o DNS de "(?P<nome>[^"]*)" responde A "(?P<ip4>[^"]*)" e AAAA "(?P<ip6>[^"]*)"'
    )
)
def dns_a_e_aaaa(nome: str, ip4: str, ip6: str, dns_duble: ScriptedResolver) -> None:
    dns_duble.add(nome, "A", ip4)
    dns_duble.add(nome, "AAAA", ip6)


@given(parsers.re(r'que o DNS de "(?P<nome>[^"]*)" responde sem registros A e sem registros AAAA'))
def dns_sem_a_nem_aaaa(nome: str) -> None:
    """Nada é roteirizado: as consultas A e AAAA devolvem resposta sem registros."""


@given(
    parsers.re(r'que o DNS de "(?P<nome>[^"]*)" responde MX "(?P<r1>[^"]*)" e MX "(?P<r2>[^"]*)"')
)
def dns_mx_dois(nome: str, r1: str, r2: str, dns_duble: ScriptedResolver) -> None:
    dns_duble.add(nome, "MX", r1, r2)


@given(parsers.re(r'que o DNS de "(?P<nome>[^"]*)" responde MX "(?P<registro>[^"]*)"'))
def dns_mx_um(nome: str, registro: str, dns_duble: ScriptedResolver) -> None:
    dns_duble.add(nome, "MX", registro)


@given(parsers.re(r'que o DNS de "(?P<nome>[^"]*)" responde sem registros MX'))
def dns_sem_mx(nome: str) -> None:
    """Nada é roteirizado: a consulta MX devolve resposta sem registros."""


@given(parsers.re(r'que o DNS de "(?P<nome>[^"]*)" responde A "(?P<ip>[^"]*)"'))
def dns_so_a(nome: str, ip: str, dns_duble: ScriptedResolver) -> None:
    dns_duble.add(nome, "A", ip)


@given(parsers.re(r'que o DNS de "(?P<nome>[^"]*)" responde NXDOMAIN'))
def dns_nxdomain(nome: str, dns_duble: ScriptedResolver) -> None:
    dns_duble.fail_all(nome, dns.resolver.NXDOMAIN())


@given(
    parsers.re(
        r'que o DNS de "(?P<nome>[^"]*)" falha com (?P<falha>SERVFAIL|tempo esgotado|'
        r"nenhum servidor disponível)"
    )
)
def dns_falha_total(nome: str, falha: str, dns_duble: ScriptedResolver) -> None:
    dns_duble.fail_all(nome, _FALHAS[falha]())


@given(
    parsers.re(r'que o DNS de "(?P<nome>[^"]*)" falha com tempo esgotado nas consultas A e AAAA')
)
def dns_falha_a_e_aaaa(nome: str, dns_duble: ScriptedResolver) -> None:
    dns_duble.fail(nome, "A", dns.resolver.LifetimeTimeout())
    dns_duble.fail(nome, "AAAA", dns.resolver.LifetimeTimeout())


# --- Quando -------------------------------------------------------------------------------------


@when(parsers.re(r'o host "(?P<nome>[^"]*)" é resolvido'))
def host_resolvido(
    nome: str, resolvedor: DnspythonResolver, estado: dict[str, Any], run: Callable[..., Any]
) -> None:
    estado["host"] = run(resolvedor.resolve_host(nome))


@when(parsers.re(r'o MX de "(?P<nome>[^"]*)" é resolvido'))
def mx_resolvido(
    nome: str, resolvedor: DnspythonResolver, estado: dict[str, Any], run: Callable[..., Any]
) -> None:
    estado["mx"] = run(resolvedor.resolve_mx(nome))


# --- Então --------------------------------------------------------------------------------------


@then(parsers.re(r"a resolução do host fica (?P<esperado>[A-Z_]+)"))
def host_fica(esperado: str, estado: dict[str, Any]) -> None:
    assert estado["host"].status == esperado


@then(parsers.re(r'os endereços são "(?P<a>[^"]*)" e "(?P<b>[^"]*)"'))
def enderecos_sao(a: str, b: str, estado: dict[str, Any]) -> None:
    assert estado["host"].addresses == (a, b)


@then("nenhum endereço é devolvido")
def nenhum_endereco(estado: dict[str, Any]) -> None:
    assert estado["host"].addresses == ()


@then(parsers.re(r"a resolução de MX fica (?P<esperado>[A-Z_]+)"))
def mx_fica(esperado: str, estado: dict[str, Any]) -> None:
    assert estado["mx"].status == esperado


@then(parsers.re(r'os servidores de e-mail são "(?P<a>[^"]*)" e "(?P<b>[^"]*)", nesta ordem'))
def servidores_nesta_ordem(a: str, b: str, estado: dict[str, Any]) -> None:
    assert [h.exchange for h in estado["mx"].hosts] == [a, b]


@then(parsers.re(r'os servidores de e-mail são "(?P<a>[^"]*)"'))
def servidor_unico(a: str, estado: dict[str, Any]) -> None:
    assert [h.exchange for h in estado["mx"].hosts] == [a]


@then("nenhum servidor de e-mail é devolvido")
def nenhum_servidor(estado: dict[str, Any]) -> None:
    assert estado["mx"].hosts == ()


@then(parsers.re(r'nenhuma consulta A ou AAAA foi feita para "(?P<nome>[^"]*)"'))
def nenhuma_a_aaaa(nome: str, dns_duble: ScriptedResolver) -> None:
    feitas = [
        c for c in dns_duble.calls if c[1] in ("A", "AAAA") and _nome_da_consulta(c[0]) == nome
    ]
    assert feitas == []


@then("nenhuma consulta DNS foi feita")
def nenhuma_consulta(dns_duble: ScriptedResolver) -> None:
    assert dns_duble.calls == []


@then(parsers.re(r'a consulta foi feita para o nome absoluto "(?P<nome>[^"]*)"'))
def consulta_absoluta(nome: str, dns_duble: ScriptedResolver) -> None:
    assert dns_duble.calls
    assert dns_duble.calls[0][0] == nome


@then("a consulta não usou lista de busca")
def sem_lista_de_busca(dns_duble: ScriptedResolver) -> None:
    assert dns_duble.calls
    assert all(kwargs["search"] is False for _, _, kwargs in dns_duble.calls)


@then("a consulta levou o prazo total configurado em DNS_LIFETIME_SECONDS")
def prazo_total(dns_duble: ScriptedResolver) -> None:
    assert dns_duble.calls
    assert all(kwargs["lifetime"] == DNS_LIFETIME_SECONDS for _, _, kwargs in dns_duble.calls)
