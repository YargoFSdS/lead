"""DnspythonResolver: higiene do nome e endereços do host (spec 06 §6 R1, R5, R6)."""

import dns.asyncresolver
import dns.exception
import dns.resolver
import pytest

from app.core.settings import Settings
from app.domain.constants import DNS_LIFETIME_SECONDS, DNS_TIMEOUT_SECONDS
from app.domain.enums import DnsStatus, MxStatus
from app.domain.models import MxHost
from app.providers.dns.dnspython_resolver import DnspythonResolver, normalize_dns_name
from app.providers.dns.factory import build_dns_resolver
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


MX_NOME = "exemplo.example"


async def test_mx_ordenado_por_prioridade() -> None:
    r, d = _resolvedor()
    d.add(MX_NOME, "MX", "20 mx2.exemplo.example", "10 mx1.exemplo.example")
    res = await r.resolve_mx(MX_NOME)
    assert res.status is MxStatus.HAS_MX
    assert res.hosts == (
        MxHost(priority=10, exchange="mx1.exemplo.example"),
        MxHost(priority=20, exchange="mx2.exemplo.example"),
    )


async def test_mx_normaliza_e_desempata_por_exchange() -> None:
    r, d = _resolvedor()
    d.add(MX_NOME, "MX", "10 MX2.Exemplo.Example.", "10 MX1.Exemplo.Example.")
    res = await r.resolve_mx(MX_NOME)
    assert [h.exchange for h in res.hosts] == ["mx1.exemplo.example", "mx2.exemplo.example"]


async def test_mx_vazio_com_a_vira_implicito() -> None:
    r, d = _resolvedor()
    d.add(MX_NOME, "A", "192.0.2.10")
    res = await r.resolve_mx(" Exemplo.Example. ")
    assert res.status is MxStatus.IMPLICIT_MX
    assert res.hosts == (MxHost(priority=0, exchange=MX_NOME),)


async def test_mx_vazio_sem_endereco() -> None:
    r, _ = _resolvedor()
    res = await r.resolve_mx(MX_NOME)
    assert res.status is MxStatus.NO_MX
    assert res.hosts == ()


async def test_null_mx() -> None:
    r, d = _resolvedor()
    d.add(MX_NOME, "MX", "0 .")
    d.add(MX_NOME, "A", "192.0.2.10")
    res = await r.resolve_mx(MX_NOME)
    assert res.status is MxStatus.NULL_MX
    assert res.hosts == ()
    assert [t for _, t, _ in d.calls] == ["MX"]


async def test_null_mx_com_outro_mx() -> None:
    r, d = _resolvedor()
    d.add(MX_NOME, "MX", "0 .", "10 mx1.exemplo.example")
    res = await r.resolve_mx(MX_NOME)
    assert res.status is MxStatus.HAS_MX
    assert res.hosts == (MxHost(priority=10, exchange="mx1.exemplo.example"),)


@pytest.mark.parametrize("exc", [dns.resolver.NXDOMAIN(), dns.resolver.YXDOMAIN()])
async def test_mx_inexistente(exc: Exception) -> None:
    r, d = _resolvedor()
    d.fail(MX_NOME, "MX", exc)
    assert (await r.resolve_mx(MX_NOME)).status is MxStatus.NO_MX


async def test_mx_vazio_e_nxdomain_em_a_aaaa() -> None:
    r, d = _resolvedor()
    d.fail(MX_NOME, "A", dns.resolver.NXDOMAIN())
    d.fail(MX_NOME, "AAAA", dns.resolver.NXDOMAIN())
    assert (await r.resolve_mx(MX_NOME)).status is MxStatus.NO_MX


@pytest.mark.parametrize(
    "exc", [dns.resolver.NoNameservers(), dns.exception.Timeout(), OSError("rede")]
)
async def test_mx_falha_temporaria(exc: Exception) -> None:
    r, d = _resolvedor()
    d.fail(MX_NOME, "MX", exc)
    res = await r.resolve_mx(MX_NOME)
    assert res.status is MxStatus.TEMPORARY_ERROR
    assert res.hosts == ()


async def test_mx_vazio_e_timeout_em_a_e_aaaa() -> None:
    r, d = _resolvedor()
    d.fail(MX_NOME, "A", dns.resolver.LifetimeTimeout())
    d.fail(MX_NOME, "AAAA", dns.resolver.LifetimeTimeout())
    assert (await r.resolve_mx(MX_NOME)).status is MxStatus.TEMPORARY_ERROR


async def test_mx_noanswer_segue_fallback() -> None:
    r, d = _resolvedor()
    d.fail(MX_NOME, "MX", dns.resolver.NoAnswer())
    d.add(MX_NOME, "AAAA", "2001:db8::10")
    assert (await r.resolve_mx(MX_NOME)).status is MxStatus.IMPLICIT_MX


@pytest.mark.parametrize("nome", INVALIDOS)
async def test_mx_nome_invalido_nao_consulta(nome: str) -> None:
    r, d = _resolvedor()
    res = await r.resolve_mx(nome)
    assert res.status is MxStatus.NO_MX
    assert res.hosts == ()
    assert d.calls == []


async def test_mx_chamada() -> None:
    r, d = _resolvedor()
    d.add(MX_NOME, "MX", "10 mx1.exemplo.example")
    await r.resolve_mx("Exemplo.Example.")
    qname, rdtype, kw = d.calls[0]
    assert (qname, rdtype) == ("exemplo.example.", "MX")
    assert kw["search"] is False
    assert kw["raise_on_no_answer"] is False
    assert kw["lifetime"] == LIFETIME


async def test_mx_nunca_not_checked() -> None:
    assert "NXDOMAIN" not in MxStatus.__members__
    r, d = _resolvedor()
    d.add(MX_NOME, "MX", "10 mx1.exemplo.example")
    for nome in (MX_NOME, "x", "nao.example"):
        assert (await r.resolve_mx(nome)).status is not MxStatus.NOT_CHECKED


def test_fabrica_devolve_resolvedor_real(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Vazio:
        timeout: float = 0.0

    monkeypatch.setattr(dns.asyncresolver, "Resolver", _Vazio)
    resolvedor = build_dns_resolver(Settings())
    assert isinstance(resolvedor, DnspythonResolver)
    assert resolvedor.timeout_seconds == DNS_TIMEOUT_SECONDS
    assert resolvedor.lifetime_seconds == DNS_LIFETIME_SECONDS
