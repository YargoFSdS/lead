"""DnspythonResolver: higiene do nome e endereços do host (spec 06 §6 R1, R5, R6)."""

import dns.exception
import dns.resolver
import pytest

from app.domain.enums import DnsStatus
from app.providers.dns.dnspython_resolver import DnspythonResolver, normalize_dns_name
from tests.fixtures.t6.dns_double import ScriptedResolver

TIMEOUT = 3.0
LIFETIME = 6.0
NOME = "exemplo.example"

INVALIDOS = [
    "",
    " ",
    "localhost",
    "192.0.2.1",
    "a..example",
    "-a.example",
    "a-.example",
    "a_b.example",
    "a.example/x",
    "exãmplo.example",
    "a" * 64 + ".example",
    ".".join(["a" * 60] * 4) + ".abcdefghij",
    "exemplo.example..",
]


def _resolvedor() -> tuple[DnspythonResolver, ScriptedResolver]:
    dublê = ScriptedResolver()
    return (
        DnspythonResolver(timeout_seconds=TIMEOUT, lifetime_seconds=LIFETIME, resolver=dublê),  # type: ignore[arg-type]
        dublê,
    )


def test_normalize_dns_name_validos() -> None:
    assert normalize_dns_name(" Exemplo.Example. ") == "exemplo.example"
    assert normalize_dns_name("www.exemplo.example") == "www.exemplo.example"
    assert normalize_dns_name("xn--exmplo-4ta.example") == "xn--exmplo-4ta.example"


@pytest.mark.parametrize("nome", INVALIDOS)
def test_normalize_dns_name_invalidos(nome: str) -> None:
    assert normalize_dns_name(nome) is None


def test_nome_de_254_caracteres_e_invalido() -> None:
    assert len(INVALIDOS[11]) == 254
    assert normalize_dns_name(INVALIDOS[11]) is None


async def test_a_e_aaaa() -> None:
    r, d = _resolvedor()
    d.add(NOME, "A", "192.0.2.10")
    d.add(NOME, "AAAA", "2001:db8::10")
    res = await r.resolve_host(NOME)
    assert res.status is DnsStatus.RESOLVES
    assert res.addresses == ("192.0.2.10", "2001:db8::10")


async def test_so_aaaa() -> None:
    r, d = _resolvedor()
    d.add(NOME, "AAAA", "2001:db8::10")
    res = await r.resolve_host(NOME)
    assert res.status is DnsStatus.RESOLVES
    assert res.addresses == ("2001:db8::10",)


async def test_mesmo_ip_duas_vezes() -> None:
    r, d = _resolvedor()
    d.add(NOME, "A", "192.0.2.10", "192.0.2.10")
    res = await r.resolve_host(NOME)
    assert res.addresses == ("192.0.2.10",)


async def test_sem_registros() -> None:
    r, _ = _resolvedor()
    res = await r.resolve_host(NOME)
    assert res.status is DnsStatus.NO_ADDRESS
    assert res.addresses == ()


async def test_a_temporario_aaaa_responde() -> None:
    r, d = _resolvedor()
    d.fail(NOME, "A", dns.resolver.LifetimeTimeout())
    d.add(NOME, "AAAA", "2001:db8::10")
    assert (await r.resolve_host(NOME)).status is DnsStatus.RESOLVES


async def test_a_vazio_aaaa_temporario() -> None:
    r, d = _resolvedor()
    d.fail(NOME, "AAAA", dns.resolver.LifetimeTimeout())
    assert (await r.resolve_host(NOME)).status is DnsStatus.TEMPORARY_ERROR


@pytest.mark.parametrize("exc", [dns.resolver.NXDOMAIN, dns.resolver.YXDOMAIN])
async def test_inexistente_nas_duas(exc: type[Exception]) -> None:
    r, d = _resolvedor()
    d.fail(NOME, "A", exc())
    d.fail(NOME, "AAAA", exc())
    res = await r.resolve_host(NOME)
    assert res.status is DnsStatus.NXDOMAIN
    assert res.addresses == ()


async def test_nxdomain_e_temporario_vale_nxdomain() -> None:
    r, d = _resolvedor()
    d.fail(NOME, "A", dns.resolver.NXDOMAIN())
    d.fail(NOME, "AAAA", dns.resolver.LifetimeTimeout())
    assert (await r.resolve_host(NOME)).status is DnsStatus.NXDOMAIN


@pytest.mark.parametrize(
    "exc",
    [
        dns.resolver.NoNameservers(),
        dns.resolver.LifetimeTimeout(),
        OSError("x"),
        dns.exception.DNSException(),
    ],
)
async def test_falhas_temporarias(exc: Exception) -> None:
    r, d = _resolvedor()
    d.fail(NOME, "A", exc)
    d.fail(NOME, "AAAA", exc)
    res = await r.resolve_host(NOME)
    assert res.status is DnsStatus.TEMPORARY_ERROR
    assert res.addresses == ()


async def test_noanswer_nas_duas() -> None:
    r, d = _resolvedor()
    d.fail(NOME, "A", dns.resolver.NoAnswer())
    d.fail(NOME, "AAAA", dns.resolver.NoAnswer())
    assert (await r.resolve_host(NOME)).status is DnsStatus.NO_ADDRESS


@pytest.mark.parametrize("nome", INVALIDOS)
async def test_nome_invalido_nao_consulta(nome: str) -> None:
    r, d = _resolvedor()
    res = await r.resolve_host(f" {nome} ")
    assert res.status is DnsStatus.NXDOMAIN
    assert res.addresses == ()
    assert d.calls == []
    assert res.fqdn == nome.strip()


async def test_chamadas() -> None:
    r, d = _resolvedor()
    res = await r.resolve_host("Exemplo.Example.")
    assert res.fqdn == NOME
    assert [(q, t) for q, t, _ in d.calls] == [
        ("exemplo.example.", "A"),
        ("exemplo.example.", "AAAA"),
    ]
    for _, _, kw in d.calls:
        assert kw["search"] is False
        assert kw["raise_on_no_answer"] is False
        assert kw["lifetime"] == LIFETIME


def test_construtor_aplica_timeout() -> None:
    _, d = _resolvedor()
    assert d.timeout == TIMEOUT


async def test_nunca_not_checked() -> None:
    r, d = _resolvedor()
    d.add(NOME, "A", "192.0.2.10")
    for nome in (NOME, "x", "nao.example"):
        assert (await r.resolve_host(nome)).status is not DnsStatus.NOT_CHECKED
