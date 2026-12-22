"""Testes unitários do SafeHttpFetcher (T4-11 a T4-15). Sem rede: tudo no transporte falso."""

from __future__ import annotations

import asyncio
import json
import ssl
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.core.errors import ConfigError
from app.core.settings import Settings
from app.domain.enums import DnsStatus, FetchStatus
from app.providers.fakes import FakeDnsResolver, FakeRateLimits
from app.providers.http.codes import FETCH_STATUS_BY_CODE, FetchCode
from app.providers.http.headers import request_headers
from app.providers.http.robots import ROBOTS_MAX_BYTES
from app.providers.http.safe_fetcher import SafeHttpFetcher
from tests.fixtures.t4.rede import FakeNet, Reply, html, redirect, status

IP = "203.0.113.10"
HOST = "empresa.example"
URL = f"https://{HOST}/contato"

Make = Callable[..., SafeHttpFetcher]


def dns_with(*hosts: tuple[str, str]) -> FakeDnsResolver:
    dns = FakeDnsResolver()
    for host, ip in hosts:
        dns.add_host(host, [ip])
    return dns


@pytest.fixture
def dns() -> FakeDnsResolver:
    return dns_with((HOST, IP))


# --- T4-11: um salto ---------------------------------------------------------------------------


async def test_sucesso_envia_ao_ip_com_host_e_sni(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, settings: Settings
) -> None:
    net.serve(IP, HOST, html("<p>ola</p>"))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert out.page.status is FetchStatus.OK
    assert out.page.text == "<p>ola</p>"
    assert out.page.requested_url == URL
    assert out.page.final_url == URL
    assert out.page.http_status == 200
    assert out.page.needs_js is False
    sent = net.pages()[0]
    assert sent.url == f"https://{IP}/contato"
    assert sent.headers["host"] == HOST
    assert sent.extensions["sni_hostname"] == HOST
    assert sent.method == "GET"
    esperado = {
        k.lower(): v
        for k, v in request_headers(settings.crawler_user_agent, HOST, robots=False).items()
    }
    assert sent.headers == esperado
    assert dns.host_calls == [HOST]


async def test_ipv6_vai_entre_colchetes(net: FakeNet, make_fetcher: Make) -> None:
    ipv6 = "2001:db8::10"
    net.serve(ipv6, HOST, html())
    out = await make_fetcher(dns=dns_with((HOST, ipv6))).fetch_detailed(URL)
    assert out.code is None
    assert net.pages()[0].ip == ipv6


async def test_fetch_devolve_a_pagina_do_detalhado(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html())
    fetcher = make_fetcher(dns=dns)
    page = await fetcher.fetch(URL)
    assert page.status is FetchStatus.OK
    assert page.text is not None
    assert page.model_dump(exclude={"fetched_at"}) == (
        await fetcher.fetch_detailed(URL)
    ).page.model_dump(exclude={"fetched_at"})


async def test_needs_js_vem_da_pagina(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(
        IP,
        HOST,
        html('<html><body><div id="root"></div><script src="a.js"></script></body></html>'),
    )
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.page.needs_js is True


async def test_proxy_do_ambiente_e_ignorado(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    for nome in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(nome, "http://proxy.invalido.example:3128")
    net.serve(IP, HOST, html())
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert len(net.pages()) == 1


async def test_endereco_remoto_diferente_falha_sem_ler_o_corpo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, Reply(**{**vars(html()), "server_addr": ("10.0.0.5", 443)}))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.ADDRESS_MISMATCH
    assert net.pages()[0].body_started is False


async def test_endereco_remoto_igual_segue(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, Reply(**{**vars(html()), "server_addr": (IP, 443)}))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None


async def test_user_agent_vazio_levanta_antes_do_dns(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, settings: Settings
) -> None:
    fetcher = make_fetcher(dns=dns, settings=settings.model_copy(update={"crawler_user_agent": ""}))
    with pytest.raises(ConfigError) as info:
        await fetcher.fetch(URL)
    assert info.value.code == "FETCH_USER_AGENT_NOT_CONFIGURED"
    assert dns.host_calls == []
    assert net.sent == []


@pytest.mark.parametrize(
    ("estado", "codigo"),
    [
        (DnsStatus.NXDOMAIN, FetchCode.DNS_NOT_FOUND),
        (DnsStatus.NO_ADDRESS, FetchCode.DNS_NOT_FOUND),
        (DnsStatus.TEMPORARY_ERROR, FetchCode.DNS_ERROR),
    ],
)
async def test_estado_do_dns_vira_codigo(
    net: FakeNet, make_fetcher: Make, estado: DnsStatus, codigo: FetchCode
) -> None:
    dns = FakeDnsResolver()
    dns.set_host_status(HOST, estado)
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is codigo
    assert net.sent == []


async def test_resolve_sem_enderecos_e_nao_encontrado(net: FakeNet, make_fetcher: Make) -> None:
    dns = FakeDnsResolver()
    dns.add_host(HOST, [])
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.DNS_NOT_FOUND


async def test_excecao_do_resolvedor_vira_dns_error(net: FakeNet, make_fetcher: Make) -> None:
    class Quebrado:
        async def resolve_host(self, fqdn: str) -> Any:
            raise RuntimeError("boom")

        async def resolve_mx(self, fqdn: str) -> Any:
            raise RuntimeError("boom")

    out = await make_fetcher(dns=Quebrado()).fetch_detailed(URL)
    assert out.code is FetchCode.DNS_ERROR
    assert out.page.status is FetchStatus.NETWORK_ERROR


async def test_politica_de_ip_barra_sem_http(net: FakeNet, make_fetcher: Make) -> None:
    out = await make_fetcher(dns=dns_with((HOST, "10.0.0.5"))).fetch_detailed(URL)
    assert out.code is FetchCode.ADDRESS_BLOCKED
    assert net.sent == []


async def test_url_invalida_nao_consulta_dns(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    out = await make_fetcher(dns=dns).fetch_detailed("ftp://empresa.example/")
    assert out.code is FetchCode.SCHEME_NOT_ALLOWED
    assert dns.host_calls == []
    assert out.page.status is FetchStatus.BLOCKED_SSRF


async def test_url_com_senha_nao_aparece_no_resultado(
    dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    out = await make_fetcher(dns=dns).fetch_detailed(
        "https://usuario:senha-ficticia@empresa.example/"
    )
    assert out.code is FetchCode.CREDENTIALS_IN_URL
    assert "senha-ficticia" not in repr(out)
    assert "usuario" not in repr(out)


@pytest.mark.parametrize(
    ("erro", "codigo"),
    [
        (httpx.ConnectError("x"), FetchCode.CONNECT_ERROR),
        (httpx.ReadTimeout("x"), FetchCode.TIMEOUT),
        (httpx.ConnectTimeout("x"), FetchCode.TIMEOUT),
        (httpx.RemoteProtocolError("x"), FetchCode.PROTOCOL_ERROR),
        (httpx.DecodingError("x"), FetchCode.PROTOCOL_ERROR),
    ],
)
async def test_excecao_do_httpx_vira_codigo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, erro: Exception, codigo: FetchCode
) -> None:
    net.serve(IP, HOST, Reply(raises=erro))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is codigo
    assert out.page.status is FETCH_STATUS_BY_CODE[codigo]
    assert out.page.text is None
    assert out.page.http_status is None
    assert out.page.needs_js is False


async def test_causa_ssl_vira_tls_error(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    erro = httpx.ConnectError("x")
    erro.__cause__ = ssl.SSLCertVerificationError("segredo-no-erro")
    net.serve(IP, HOST, Reply(raises=erro))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.TLS_ERROR
    assert "segredo-no-erro" not in repr(out)


async def test_cancelamento_do_transporte_propaga(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, Reply(raises=asyncio.CancelledError()))
    with pytest.raises(asyncio.CancelledError):
        await make_fetcher(dns=dns).fetch_detailed(URL)


async def test_status_http_e_retry_after(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, status(429, retry_after="120", content_type="text/html"))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.HTTP_STATUS
    assert out.page.http_status == 429
    assert out.page.retry_after_seconds == 120.0
    assert out.page.text is None
    assert out.page.status is FetchStatus.HTTP_ERROR
    assert net.pages()[0].body_started is False


async def test_3xx_sem_redirecionar_neste_ponto_nao_vaza_corpo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, status(302))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.HTTP_STATUS
    assert out.page.http_status == 302


@pytest.mark.parametrize("tipo", ["application/pdf", "text/plain", "image/png"])
async def test_mime_nao_permitido_sem_ler_o_corpo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, tipo: str
) -> None:
    net.serve(IP, HOST, html("x", content_type=tipo))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.MIME_NOT_ALLOWED
    assert out.page.content_type == tipo
    assert net.pages()[0].body_started is False


async def test_sem_content_type_e_recusado(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html("x", content_type=None))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.MIME_NOT_ALLOWED


async def test_content_length_acima_do_limite_nao_le_o_corpo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, settings: Settings
) -> None:
    limite = settings.crawl_max_response_bytes
    net.serve(IP, HOST, html("oi", content_length=str(limite + 1)))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.RESPONSE_TOO_LARGE
    assert net.pages()[0].body_started is False


async def test_corpo_no_limite_passa_e_um_byte_a_mais_falha(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, settings: Settings
) -> None:
    limite = settings.crawl_max_response_bytes
    net.serve(
        IP, HOST, Reply(headers={"content-type": "text/html"}, chunks=[b"a" * limite]), path="/ok"
    )
    net.serve(
        IP,
        HOST,
        Reply(headers={"content-type": "text/html"}, chunks=[b"a" * (limite + 1)]),
        path="/mais",
    )
    fetcher = make_fetcher(dns=dns)
    assert (await fetcher.fetch_detailed(f"https://{HOST}/ok")).code is None
    out = await fetcher.fetch_detailed(f"https://{HOST}/mais")
    assert out.code is FetchCode.RESPONSE_TOO_LARGE
    assert out.page.text is None


async def test_encoding_nao_permitido(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html("x", content_encoding="br"))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.ENCODING_NOT_ALLOWED
    assert out.page.status is FetchStatus.UNSUPPORTED_MIME


async def test_uma_instancia_nao_guarda_cookie_entre_chamadas(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html(set_cookie="sid=1"))
    fetcher = make_fetcher(dns=dns)
    await fetcher.fetch(URL)
    await fetcher.fetch(URL)
    assert all("cookie" not in s.headers for s in net.sent)


# --- T4-12: redirecionamentos e semáforo por host ------------------------------------------------

OUTRO = "outro.example"
OUTRO_IP = "203.0.113.20"


@pytest.mark.parametrize(
    ("location", "final"),
    [
        ("/novo", f"https://{HOST}/novo"),
        (f"https://{HOST}/abs", f"https://{HOST}/abs"),
        ("/novo#frag", f"https://{HOST}/novo"),
        ("novo?x=1", f"https://{HOST}/novo?x=1"),
    ],
)
@pytest.mark.parametrize("codigo", [301, 302, 303, 307, 308])
async def test_redirecionamento_e_seguido(
    net: FakeNet,
    dns: FakeDnsResolver,
    make_fetcher: Make,
    location: str,
    final: str,
    codigo: int,
) -> None:
    net.serve(IP, HOST, redirect(location, status=codigo), path="/contato")
    net.serve(
        IP, HOST, html("<p>fim</p>"), path=final.removeprefix(f"https://{HOST}").split("?")[0]
    )
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert out.page.final_url == final
    assert out.page.requested_url == URL
    assert out.hop == 1
    assert len(net.pages()) == 2
    assert dns.host_calls == [HOST]


async def test_3xx_sem_location_e_http_status(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, status(302))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.HTTP_STATUS
    assert out.page.http_status == 302


async def test_cadeia_de_tres_e_aceita(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, redirect("/b"), path="/a")
    net.serve(IP, HOST, redirect("/c"), path="/b")
    net.serve(IP, HOST, redirect("/d"), path="/c")
    net.serve(IP, HOST, html(), path="/d")
    out = await make_fetcher(dns=dns).fetch_detailed(f"https://{HOST}/a")
    assert out.code is None
    assert len(net.pages()) == 4


async def test_quarto_redirecionamento_e_recusado_sem_requisitar(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    for a, b in (("a", "b"), ("b", "c"), ("c", "d"), ("d", "e")):
        net.serve(IP, HOST, redirect(f"/{b}"), path=f"/{a}")
    net.serve(IP, HOST, html(), path="/e")
    out = await make_fetcher(dns=dns).fetch_detailed(f"https://{HOST}/a")
    assert out.code is FetchCode.TOO_MANY_REDIRECTS
    assert out.hop == 4
    assert len(net.pages()) == 4
    assert out.page.status is FetchStatus.TOO_MANY_REDIRECTS


@pytest.mark.parametrize(
    ("location", "codigo"),
    [
        ("http://169.254.169.254/latest/meta-data/", FetchCode.HOST_NOT_ALLOWED),
        ("http://127.0.0.1:8000/admin", FetchCode.HOST_NOT_ALLOWED),
        ("http://localhost/", FetchCode.HOST_NOT_ALLOWED),
        ("http://interno.example/", FetchCode.ADDRESS_BLOCKED),
        ("file:///etc/passwd", FetchCode.SCHEME_NOT_ALLOWED),
        ("ftp://empresa.example/", FetchCode.SCHEME_NOT_ALLOWED),
        ("https://usuario:senha-ficticia@empresa.example/", FetchCode.CREDENTIALS_IN_URL),
        ("http://empresa.example:8080/", FetchCode.PORT_NOT_ALLOWED),
    ],
)
async def test_redirecionamento_inseguro_e_recusado_no_salto_1(
    net: FakeNet, make_fetcher: Make, location: str, codigo: FetchCode
) -> None:
    dns = dns_with((HOST, IP), ("interno.example", "10.0.0.5"))
    net.serve(IP, HOST, redirect(location))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is codigo
    assert out.hop == 1
    assert len(net.pages()) == 1
    assert "senha-ficticia" not in repr(out)


async def test_downgrade_para_http_e_seguido(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, redirect(f"http://{HOST}/"), scheme="https")
    net.serve(IP, HOST, html(), scheme="http")
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert out.page.final_url == f"http://{HOST}/"


async def test_host_novo_e_resolvido_uma_vez_e_voltar_ao_mesmo_nao_repete(
    net: FakeNet, make_fetcher: Make
) -> None:
    dns = dns_with((HOST, IP), (OUTRO, OUTRO_IP))
    net.serve(IP, HOST, redirect(f"https://{OUTRO}/x"), path="/contato")
    net.serve(OUTRO_IP, OUTRO, redirect(f"https://{HOST}/fim"), path="/x")
    net.serve(IP, HOST, html(), path="/fim")
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert dns.host_calls == [HOST, OUTRO]


async def test_semaforo_e_trocado_a_cada_salto(net: FakeNet, make_fetcher: Make) -> None:
    dns = dns_with((HOST, IP), (OUTRO, OUTRO_IP))
    rate = FakeRateLimits()
    net.serve(IP, HOST, redirect(f"https://{OUTRO}/x"), path="/contato")
    net.serve(OUTRO_IP, OUTRO, html(), path="/x")
    await make_fetcher(dns=dns, rate_limits=rate).fetch_detailed(URL)
    assert rate.events == [
        ("host", HOST),  # robots.txt
        ("host", HOST),
        ("host", OUTRO),  # robots.txt do destino
        ("host", OUTRO),
    ]


async def test_nenhum_cookie_authorization_referer_em_salto_algum(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, redirect("/b", set_cookie="sid=segredo"), path="/contato")
    net.serve(IP, HOST, html(), path="/b")
    await make_fetcher(dns=dns).fetch_detailed(URL)
    for sent in net.sent:
        assert not {"cookie", "authorization", "referer"} & sent.headers.keys()


async def test_ip_barrado_no_destino_do_salto(net: FakeNet, make_fetcher: Make) -> None:
    dns = dns_with((HOST, IP), (OUTRO, "192.168.0.9"))
    net.serve(IP, HOST, redirect(f"https://{OUTRO}/"))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.ADDRESS_BLOCKED
    assert out.hop == 1
    assert all(s.ip != "192.168.0.9" for s in net.sent)


# --- T4-13: robots.txt dentro do fetcher ---------------------------------------------------------

ORIGIN = f"https://{HOST}"


def texto(corpo: str, **cabecalhos: str) -> Reply:
    return html(corpo, content_type="text/plain", **cabecalhos)


def robots_requests(net: FakeNet, host: str = HOST) -> list[Any]:
    return [s for s in net.sent if s.path == "/robots.txt" and s.host == host]


PROIBE_PRIVADO = "User-agent: *\nDisallow: /privado\n"


@pytest.mark.parametrize(
    ("resposta", "estado"),
    [
        (texto(PROIBE_PRIVADO), "OK"),
        (texto(""), "ABSENT"),
        (html("<html>erro</html>"), "ABSENT"),
        (status(404), "ABSENT"),
        (status(410), "ABSENT"),
        (status(400), "ABSENT"),
        (status(401), "FORBIDDEN"),
        (status(403), "FORBIDDEN"),
        (status(429), "UNAVAILABLE"),
        (status(500), "UNAVAILABLE"),
        (status(503), "UNAVAILABLE"),
        (Reply(raises=httpx.ReadTimeout("x")), "UNAVAILABLE"),
        (Reply(raises=httpx.ConnectError("x")), "UNAVAILABLE"),
        (
            Reply(headers={"content-type": "text/plain"}, chunks=[b"a" * (ROBOTS_MAX_BYTES + 1)]),
            "UNAVAILABLE",
        ),
    ],
)
async def test_tabela_de_robots(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, resposta: Reply, estado: str
) -> None:
    net.robots(HOST, resposta)
    policy = await make_fetcher(dns=dns).robots_policy(ORIGIN)
    assert policy.status == estado


async def test_robots_ok_aplica_regras_e_crawl_delay(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.robots(HOST, texto("User-agent: LeadIntelligenceBR-Test\nCrawl-delay: 4\nDisallow: /x\n"))
    policy = await make_fetcher(dns=dns).robots_policy(ORIGIN)
    assert policy.crawl_delay == 4.0
    assert not policy.allows(f"{ORIGIN}/x")
    assert policy.allows(f"{ORIGIN}/y")


async def test_dns_temporario_do_robots_indisponivel(net: FakeNet, make_fetcher: Make) -> None:
    dns = FakeDnsResolver()
    dns.set_host_status(HOST, DnsStatus.TEMPORARY_ERROR)
    assert (await make_fetcher(dns=dns).robots_policy(ORIGIN)).status == "UNAVAILABLE"


async def test_redirecionamento_inseguro_do_robots_e_indisponivel(
    net: FakeNet, make_fetcher: Make
) -> None:
    dns = dns_with((HOST, IP), ("interno.example", "10.0.0.5"))
    net.robots(HOST, redirect("http://interno.example/robots.txt"))
    assert (await make_fetcher(dns=dns).robots_policy(ORIGIN)).status == "UNAVAILABLE"
    assert all(s.ip != "10.0.0.5" for s in net.sent)


async def test_robots_em_laco_de_redirecionamento_e_indisponivel(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.robots(HOST, redirect("/robots.txt"))
    assert (await make_fetcher(dns=dns).robots_policy(ORIGIN)).status == "UNAVAILABLE"
    assert len(robots_requests(net)) == 4


async def test_redirecionamento_do_robots_para_outro_host_nao_consulta_o_robots_dele(
    net: FakeNet, make_fetcher: Make
) -> None:
    dns = dns_with((HOST, IP), (OUTRO, OUTRO_IP))
    net.robots(HOST, redirect(f"https://{OUTRO}/regras.txt"))
    net.serve(OUTRO_IP, OUTRO, texto("User-agent: *\nDisallow: /privado\n"), path="/regras.txt")
    policy = await make_fetcher(dns=dns).robots_policy(ORIGIN)
    assert policy.status == "OK"
    assert robots_requests(net, OUTRO) == []
    assert dns.host_calls == [HOST, OUTRO]


async def test_pagina_proibida_nao_e_requisitada(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, texto(PROIBE_PRIVADO))
    out = await make_fetcher(dns=dns).fetch_detailed(f"{ORIGIN}/privado/x")
    assert out.code is FetchCode.ROBOTS_DISALLOWED
    assert out.page.status is FetchStatus.BLOCKED_ROBOTS
    assert net.pages() == []
    assert len(robots_requests(net)) == 1


async def test_pagina_permitida_passa_pelo_robots(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, texto(PROIBE_PRIVADO))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert dns.host_calls == [HOST]


@pytest.mark.parametrize("resposta", [status(401), status(403)])
async def test_robots_proibido_bloqueia_tudo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, resposta: Reply
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, resposta)
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.ROBOTS_DISALLOWED
    assert net.pages() == []


@pytest.mark.parametrize(
    "resposta", [status(503), status(429), Reply(raises=httpx.ReadTimeout("x"))]
)
async def test_robots_indisponivel_nao_requisita_a_pagina(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, resposta: Reply
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, resposta)
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.ROBOTS_UNAVAILABLE
    assert out.page.status is FetchStatus.TIMEOUT
    assert net.pages() == []


async def test_cache_de_robots_por_uma_hora(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    net.serve(IP, HOST, html())
    fetcher = make_fetcher(dns=dns)
    await fetcher.fetch(URL)
    await fetcher.fetch(URL)
    assert len(robots_requests(net)) == 1
    clock.advance(3_700)
    await fetcher.fetch(URL)
    assert len(robots_requests(net)) == 2


async def test_robots_indisponivel_e_reaproveitado_por_um_minuto(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, status(503))
    fetcher = make_fetcher(dns=dns)
    await fetcher.fetch(URL)
    await fetcher.fetch(URL)
    assert len(robots_requests(net)) == 1
    clock.advance(120)
    await fetcher.fetch(URL)
    assert len(robots_requests(net)) == 2


async def test_robots_e_pagina_do_mesmo_host_fazem_uma_consulta_dns(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html())
    await make_fetcher(dns=dns).fetch(URL)
    assert dns.host_calls == [HOST]


async def test_robots_do_destino_e_consultado_antes_do_destino(
    net: FakeNet, make_fetcher: Make
) -> None:
    dns = dns_with((HOST, IP), (OUTRO, OUTRO_IP))
    net.serve(IP, HOST, redirect(f"https://{OUTRO}/privado"))
    net.serve(OUTRO_IP, OUTRO, html(), path="/privado")
    net.robots(OUTRO, texto(PROIBE_PRIVADO))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.ROBOTS_DISALLOWED
    assert out.hop == 1
    assert len(robots_requests(net, OUTRO)) == 1
    assert [s.host for s in net.pages()] == [HOST]


async def test_requisicao_do_robots_leva_accept_proprio_e_mesmo_user_agent(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, settings: Settings
) -> None:
    net.serve(IP, HOST, html())
    await make_fetcher(dns=dns).fetch(URL)
    robots = robots_requests(net)[0]
    esperado = {
        k.lower(): v
        for k, v in request_headers(settings.crawler_user_agent, HOST, robots=True).items()
    }
    assert robots.headers == esperado
    assert robots.extensions["sni_hostname"] == HOST


async def test_robots_policy_usa_o_cache_do_fetch(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html())
    fetcher = make_fetcher(dns=dns)
    await fetcher.fetch(URL)
    policy = await fetcher.robots_policy(ORIGIN)
    assert policy.status == "ABSENT"
    assert len(robots_requests(net)) == 1


async def test_origem_invalida_em_robots_policy_e_indisponivel(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    assert (await make_fetcher(dns=dns).robots_policy("ftp://x.example")).status == "UNAVAILABLE"
    assert net.sent == []


async def test_conteudo_do_robots_nao_vai_para_o_log(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, log_lines: list[str]
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, texto("# segredo-robots\nUser-agent: *\nDisallow: /segredo-robots\n"))
    await make_fetcher(dns=dns).fetch(f"{ORIGIN}/segredo-robots")
    assert log_lines
    assert all("segredo-robots" not in linha for linha in log_lines)


async def test_endereco_remoto_diferente_no_robots_tambem_barra_a_pagina(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html())
    net.force_server_addr("10.0.0.5")
    fetcher = make_fetcher(dns=dns)
    out = await fetcher.fetch_detailed(URL)
    assert out.code is FetchCode.ADDRESS_MISMATCH
    assert out.page.text is None
    assert all(not s.body_started for s in net.sent)
    assert net.pages() == []  # a página não é enviada à conexão desviada
    # nada do robots foi guardado: a próxima chamada pergunta de novo
    assert (await fetcher.robots_policy(ORIGIN)).status == "UNAVAILABLE"
    await fetcher.fetch(URL)
    assert len(robots_requests(net)) == 3
    assert net.pages() == []


# --- T4-14: ritmo (R14) e prazo total (R7) --------------------------------------------------------

DELAY_10 = "User-agent: *\nCrawl-delay: 10\n"


async def test_pausa_padrao_de_um_segundo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    net.serve(IP, HOST, html())
    fetcher = make_fetcher(dns=dns)
    await fetcher.fetch(URL)
    assert clock.slept == [1.0]  # o robots.txt foi a primeira requisição ao host
    await fetcher.fetch(URL)
    assert clock.slept == [1.0, 1.0]


async def test_crawl_delay_declarado_vale(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, texto("User-agent: *\nCrawl-delay: 5\n"))
    await make_fetcher(dns=dns).fetch(URL)
    assert clock.slept == [5.0]


async def test_crawl_delay_acima_do_teto_serve_so_a_raiz(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, texto("User-agent: *\nCrawl-delay: 60\n"))
    fetcher = make_fetcher(dns=dns)
    for caminho in ("/contato", "/?a=1"):
        out = await fetcher.fetch_detailed(f"{ORIGIN}{caminho}")
        assert out.code is FetchCode.ROBOTS_DELAY_EXCEEDED
        assert out.page.status is FetchStatus.BLOCKED_ROBOTS
    assert net.pages() == []
    assert clock.slept == []
    raiz = await fetcher.fetch_detailed(f"{ORIGIN}/")
    assert raiz.code is None
    assert clock.slept == [10.0]


async def test_primeira_requisicao_ao_host_nao_espera(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    await make_fetcher(dns=dns).robots_policy(ORIGIN)
    assert clock.slept == []


async def test_tres_requisicoes_com_delay_10_passam_no_prazo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    net.robots(HOST, texto(DELAY_10))
    net.serve(IP, HOST, redirect("/b"), path="/contato")
    net.serve(IP, HOST, html(), path="/b")
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert sum(clock.slept) >= 20


async def test_dois_trechos_de_oito_segundos_estouram_o_prazo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    lento = Reply(headers={"content-type": "text/html"}, chunks=[b"x"], seconds_before=8)
    net.serve(
        IP, HOST, Reply(status=302, headers={"location": "/b"}, seconds_before=8), path="/contato"
    )
    net.serve(IP, HOST, lento, path="/b")
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.TIMEOUT
    assert out.page.status is FetchStatus.TIMEOUT
    assert out.page.text is None


async def test_dois_trechos_de_sete_segundos_com_pausa_de_dez_passam(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.robots(HOST, texto(DELAY_10))
    net.serve(
        IP, HOST, Reply(status=302, headers={"location": "/b"}, seconds_before=7), path="/contato"
    )
    net.serve(
        IP,
        HOST,
        Reply(headers={"content-type": "text/html"}, chunks=[b"x"], seconds_before=7),
        path="/b",
    )
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None


async def test_espera_longa_pelo_semaforo_nao_conta(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    class Lento(FakeRateLimits):
        def host(self, host: str) -> Any:
            clock.advance(30)
            return super().host(host)

    net.serve(IP, HOST, html())
    out = await make_fetcher(dns=dns, rate_limits=Lento()).fetch_detailed(URL)
    assert out.code is None


async def test_corpo_lento_estoura_o_prazo_e_a_leitura_para(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(
        IP,
        HOST,
        Reply(
            headers={"content-type": "text/html"}, chunks=[b"a" * 65_536] * 20, seconds_per_chunk=1
        ),
    )
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.TIMEOUT
    assert net.pages()[0].body_bytes < 20 * 65_536


async def test_sleep_que_nao_avanca_nao_gera_laco(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, clock: Any
) -> None:
    class Parado(type(clock)):  # type: ignore[misc]
        async def sleep(self, seconds: float) -> None:
            self.slept.append(seconds)

    parado = Parado(clock.now())
    net.clock = parado
    net.serve(IP, HOST, html())
    fetcher = make_fetcher(dns=dns, clock=parado)
    await fetcher.fetch(URL)
    await fetcher.fetch(URL)
    assert len(parado.slept) == 2


# --- T4-15: log sem dado sensível e cobertura de todos os códigos ---------------------------


def hop_events(log_lines: list[str]) -> list[dict[str, Any]]:
    eventos = [json.loads(linha) for linha in log_lines]
    return [e for e in eventos if e.get("event") == "fetch.hop"]


async def test_um_evento_por_salto_com_os_campos_de_r12(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, log_lines: list[str]
) -> None:
    net.serve(IP, HOST, redirect("/b"), path="/contato")
    net.serve(IP, HOST, html(), path="/b")
    await make_fetcher(dns=dns).fetch(URL)
    eventos = hop_events(log_lines)
    assert [e["hop"] for e in eventos] == [1]  # um evento por resultado, com o salto final
    evento = eventos[0]
    assert {
        "host",
        "scheme",
        "hop",
        "http_status",
        "fetch_status",
        "fetch_code",
        "bytes_read",
        "elapsed_ms",
    } <= evento.keys()
    assert evento["host"] == HOST
    assert evento["scheme"] == "https"
    assert evento["fetch_status"] == "OK"
    assert evento["fetch_code"] is None


async def test_log_nao_tem_caminho_query_corpo_location_nem_mensagem_do_httpx(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, log_lines: list[str]
) -> None:
    net.serve(
        IP, HOST, redirect("/SENTINELA-LOCATION?q=SENTINELA-LOCQUERY"), path="/SENTINELA-CAMINHO"
    )
    net.serve(IP, HOST, html("SENTINELA-CORPO"), path="/SENTINELA-LOCATION")
    fetcher = make_fetcher(dns=dns)
    out = await fetcher.fetch_detailed(f"{ORIGIN}/SENTINELA-CAMINHO?token=SENTINELA-QUERY")
    assert out.code is None
    net.serve(IP, HOST, Reply(raises=httpx.ConnectError("SENTINELA-EXCECAO")), path="/erro")
    falha = await fetcher.fetch_detailed(f"{ORIGIN}/erro")
    assert falha.code is FetchCode.CONNECT_ERROR
    texto_do_log = "\n".join(log_lines)
    assert texto_do_log
    for sentinela in (
        "SENTINELA-CAMINHO",
        "SENTINELA-QUERY",
        "SENTINELA-CORPO",
        "SENTINELA-LOCATION",
        "SENTINELA-LOCQUERY",
        "SENTINELA-EXCECAO",
        "/erro",
    ):
        assert sentinela not in texto_do_log
    assert "SENTINELA-EXCECAO" not in repr(falha)


async def test_repr_de_falha_nao_traz_corpo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html("SENTINELA-CORPO", status=500))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.HTTP_STATUS
    assert "SENTINELA-CORPO" not in repr(out)


async def test_url_barrada_e_logada_sem_url(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, log_lines: list[str]
) -> None:
    await make_fetcher(dns=dns).fetch("https://usuario:senha-ficticia@empresa.example/segredo?x=1")
    texto_do_log = "\n".join(log_lines)
    assert "senha-ficticia" not in texto_do_log
    assert "segredo" not in texto_do_log
    assert hop_events(log_lines)[0]["fetch_code"] == "CREDENTIALS_IN_URL"


Setup = Callable[[FakeNet, FakeDnsResolver], str]


def _loop(net: FakeNet, dns: FakeDnsResolver) -> str:
    net.serve(IP, HOST, redirect("/a"), path="/a")
    return f"{ORIGIN}/a"


def _com(reply: Reply) -> Setup:
    def setup(net: FakeNet, dns: FakeDnsResolver) -> str:
        net.serve(IP, HOST, reply)
        return URL

    return setup


def _dns_status(estado: DnsStatus) -> Setup:
    def setup(net: FakeNet, dns: FakeDnsResolver) -> str:
        dns.set_host_status(HOST, estado)
        return URL

    return setup


def _dns_ip(ip: str) -> Setup:
    def setup(net: FakeNet, dns: FakeDnsResolver) -> str:
        dns.add_host(HOST, [ip])
        return URL

    return setup


def _robots(reply: Reply, caminho: str = "/") -> Setup:
    def setup(net: FakeNet, dns: FakeDnsResolver) -> str:
        net.serve(IP, HOST, html())
        net.robots(HOST, reply)
        return f"{ORIGIN}{caminho}"

    return setup


def _url(url: str) -> Setup:
    return lambda net, dns: url


_ssl = httpx.ConnectError("x")
_ssl.__cause__ = ssl.SSLError("x")

PRODUZ: dict[FetchCode, Setup] = {
    FetchCode.INVALID_URL: _url("https://empresa .example/"),
    FetchCode.SCHEME_NOT_ALLOWED: _url("ftp://empresa.example/"),
    FetchCode.CREDENTIALS_IN_URL: _url("https://u@empresa.example/"),
    FetchCode.HOST_NOT_ALLOWED: _url("https://localhost/"),
    FetchCode.PORT_NOT_ALLOWED: _url("https://empresa.example:8080/"),
    FetchCode.ADDRESS_BLOCKED: _dns_ip("10.0.0.5"),
    FetchCode.ADDRESS_MISMATCH: _com(Reply(**{**vars(html()), "server_addr": ("10.0.0.5", 443)})),
    FetchCode.DNS_NOT_FOUND: _dns_status(DnsStatus.NXDOMAIN),
    FetchCode.DNS_ERROR: _dns_status(DnsStatus.TEMPORARY_ERROR),
    FetchCode.CONNECT_ERROR: _com(Reply(raises=httpx.ConnectError("x"))),
    FetchCode.TLS_ERROR: _com(Reply(raises=_ssl)),
    FetchCode.TIMEOUT: _com(Reply(raises=httpx.ReadTimeout("x"))),
    FetchCode.TOO_MANY_REDIRECTS: _loop,
    FetchCode.RESPONSE_TOO_LARGE: _com(html("x", content_length="999999999")),
    FetchCode.MIME_NOT_ALLOWED: _com(html("x", content_type="application/pdf")),
    FetchCode.ENCODING_NOT_ALLOWED: _com(html("x", content_encoding="br")),
    FetchCode.HTTP_STATUS: _com(status(404)),
    FetchCode.PROTOCOL_ERROR: _com(Reply(raises=httpx.RemoteProtocolError("x"))),
    FetchCode.ROBOTS_DISALLOWED: _robots(texto("User-agent: *\nDisallow: /\n")),
    FetchCode.ROBOTS_UNAVAILABLE: _robots(status(503)),
    FetchCode.ROBOTS_DELAY_EXCEEDED: _robots(texto("User-agent: *\nCrawl-delay: 99\n"), "/x"),
}


def test_todo_codigo_tem_um_caso() -> None:
    assert set(PRODUZ) == set(FetchCode)


@pytest.mark.parametrize("codigo", list(FetchCode))
async def test_cada_codigo_e_produzido(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, codigo: FetchCode
) -> None:
    url = PRODUZ[codigo](net, dns)
    out = await make_fetcher(dns=dns).fetch_detailed(url)
    assert out.code is codigo
    assert out.page.status is FETCH_STATUS_BY_CODE[codigo]
    assert out.page.text is None


# --- revisão de segurança do marco 1 ---------------------------------------------------------


@pytest.mark.parametrize("charset", ["undefined", "idna", "punycode"])
async def test_charset_malicioso_nao_levanta(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, charset: str
) -> None:
    net.serve(IP, HOST, html("<p>ola</p>", content_type=f"text/html; charset={charset}"))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert out.page.text == "<p>ola</p>"


@pytest.mark.parametrize("linha", ["Crawl-delay: \u00b2", "Crawl-delay: " + "9" * 4400])
async def test_robots_com_valor_numerico_hostil_nao_levanta(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, linha: str
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, texto(f"User-agent: *\n{linha}\n"))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code in (None, FetchCode.ROBOTS_UNAVAILABLE)


@pytest.mark.parametrize(
    "caminho", ["/public/../privado/x", "/./privado/x", "/%23/../privado/x", "//privado/x"]
)
async def test_dot_segments_nao_furam_o_robots(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, caminho: str
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, texto(PROIBE_PRIVADO))
    out = await make_fetcher(dns=dns).fetch_detailed(f"{ORIGIN}{caminho}")
    assert out.code is FetchCode.ROBOTS_DISALLOWED
    assert net.pages() == []


async def test_caminho_checado_e_o_enviado(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html())
    out = await make_fetcher(dns=dns).fetch_detailed(f"{ORIGIN}/a/../b/c?q=1")
    assert out.code is None
    assert out.page.final_url == f"{ORIGIN}/b/c?q=1"
    assert net.pages()[0].path == "/b/c?q=1"


async def test_url_com_surrogate_solto_e_invalida_sem_levantar(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    out = await make_fetcher(dns=dns).fetch_detailed(f"{ORIGIN}/\ud800")
    assert out.code is FetchCode.INVALID_URL
    assert net.sent == []


async def test_url_invalida_nao_ecoa_caminho_nem_query_no_resultado(
    make_fetcher: Make, dns: FakeDnsResolver
) -> None:
    out = await make_fetcher(dns=dns).fetch_detailed("ftp://empresa.example/segredo?token=abc")
    assert "segredo" not in out.page.requested_url
    assert "token" not in out.page.final_url
    assert out.page.requested_url in ("", "ftp://empresa.example")


async def test_content_length_nao_ascii_nao_levanta(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    base = html()
    # o httpx real entrega o valor como str latin-1 ("²"); a fixture aceita bytes
    net.serve(
        IP, HOST, Reply(**{**vars(base), "headers": {**base.headers, "content-length": b"\xb2"}})
    )
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None


async def test_content_length_gigante_nao_levanta(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html(content_length="9" * 5000))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.RESPONSE_TOO_LARGE


async def test_content_type_longo_e_truncado(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html(content_type="text/html; x=" + "a" * 5000))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is None
    assert out.page.content_type is not None
    assert len(out.page.content_type) <= 255


async def test_repr_do_desfecho_nao_traz_caminho_query_nem_corpo(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html("<p>corpo-sigiloso-77</p>"))
    out = await make_fetcher(dns=dns).fetch_detailed(f"{ORIGIN}/caminho-sigiloso?q=token-88")
    assert out.code is None
    texto_repr = repr(out)
    for segredo in ("corpo-sigiloso-77", "caminho-sigiloso", "token-88"):
        assert segredo not in texto_repr
    assert HOST in texto_repr
    assert "200" in texto_repr


def test_loggers_do_httpx_ficam_em_warning_ou_acima() -> None:
    import logging

    from app.core.logging import configure_logging

    for nome in ("httpx", "httpcore"):
        assert logging.getLogger(nome).getEffectiveLevel() >= logging.WARNING
    configure_logging()
    for nome in ("httpx", "httpcore"):
        assert logging.getLogger(nome).getEffectiveLevel() >= logging.WARNING


# --- resíduos da revisão de seguimento ---------------------------------------------------------

SEPARADORES_CODIFICADOS = [
    "/public/..%2fprivate/x",
    "/public/%2e%2e%2Fprivate/x",
    "/%2fprivate/x",
    "/..%2f..%2fprivate/x",
    "/public/..%5cprivate/x",
    "/public/..%5Cprivate/x",
    "/public\\..\\private\\x",
    "/public/..;/private/x",
]


@pytest.mark.parametrize("caminho", SEPARADORES_CODIFICADOS)
async def test_separador_codificado_nao_contorna_o_robots(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make, caminho: str
) -> None:
    net.serve(IP, HOST, html())
    net.robots(HOST, texto("User-agent: *\nDisallow: /private\n"))
    out = await make_fetcher(dns=dns).fetch_detailed(f"{ORIGIN}{caminho}")
    assert out.code in (FetchCode.ROBOTS_DISALLOWED, FetchCode.INVALID_URL)
    assert net.pages() == []


async def test_location_com_separador_codificado_nao_contorna_o_robots(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, redirect("/public/..%2fprivate/x"), path="/contato")
    net.serve(IP, HOST, html(), path="/public/..%2fprivate/x")
    net.robots(HOST, texto("User-agent: *\nDisallow: /private\n"))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is not None
    assert [p.path for p in net.pages()] == ["/contato"]


async def test_content_length_com_mais_de_18_digitos_e_grande_demais(
    net: FakeNet, dns: FakeDnsResolver, make_fetcher: Make
) -> None:
    net.serve(IP, HOST, html(content_length="9" * 19))
    out = await make_fetcher(dns=dns).fetch_detailed(URL)
    assert out.code is FetchCode.RESPONSE_TOO_LARGE
