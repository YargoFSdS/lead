"""Mundo e steps de preparação da T4 (spec 04 §7; plano T4-02).

Steps `Dado`/`Mas` que montam o cenário: CRAWLER_USER_AGENT, política de IP, DNS falso,
robots.txt, servidor simulado e variáveis de proxy. Os steps de ação e de verificação ficam
em cada `test_<assunto>.py` (T4-03 em diante).
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
import time
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from pytest_bdd import given, parsers, then, when

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.enums import DnsStatus
from app.providers.http import html_worker
from app.providers.http.ip_policy import IpPolicy
from app.providers.http.safe_fetcher import SafeHttpFetcher
from app.services.contact_extraction.extractor import SiteContact, extract_contacts
from app.services.crawling.crawler import CrawledPage, CrawlStatus, DomainCrawler
from tests.conftest import Fakes
from tests.fixtures.t4.concorrencia import LockingRateLimits
from tests.fixtures.t4.rede import FakeNet, Reply, Sent, html, redirect, status
from tests.fixtures.t4.servidor import interpreta
from tests.fixtures.t4.sites import rotas_do_site

FIXTURES_T4 = Path(__file__).parents[2] / "fixtures" / "t4"
SITES_T4 = FIXTURES_T4 / "sites"
_ESQUEMAS_DO_SITE = ("http", "https")
RunFn = Callable[[Awaitable[Any]], Any]


def pytest_configure(config: pytest.Config) -> None:
    """Registra o marcador `marco1` das features da T4 (sem ele a coleta é recusada)."""
    config.addinivalue_line("markers", "marco1: marco 1 da trilha T4 (fetcher seguro)")


@dataclass
class T4World:
    """Estado de um cenário da T4 (plano, "Arnês de teste")."""

    net: FakeNet
    fakes: Fakes
    settings: Settings
    fetcher_clock: FrozenClock
    ip_policy: IpPolicy = field(default_factory=IpPolicy)
    dns_ips: dict[str, tuple[str, ...]] = field(default_factory=dict)
    outcomes: list[Any] = field(default_factory=list)
    error: Exception | None = None
    crawl: Any = None
    real_sleeps: list[float] = field(default_factory=list)
    mark: int = 0
    _fetcher: SafeHttpFetcher | None = None

    def fetcher(self) -> SafeHttpFetcher:
        """Fetcher real sobre o transporte simulado; criado na primeira chamada."""
        if self._fetcher is None:
            self._fetcher = SafeHttpFetcher(
                dns=self.fakes.dns,
                rate_limits=self.fakes.rate_limits,
                settings=self.settings,
                clock=self.fetcher_clock,
                ip_policy=self.ip_policy,
                transport=self.net.transport(),
            )
        return self._fetcher


@pytest.fixture
def fakes(fakes: Fakes) -> Fakes:
    """Nos cenários da T4 a exclusão de verdade vale: `LockingRateLimits` (plano, T4-01)."""
    return dataclasses.replace(fakes, rate_limits=LockingRateLimits())


@pytest.fixture
def t4(
    clock: FrozenClock,
    settings: Settings,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
) -> T4World:
    world = T4World(
        net=FakeNet(clock),
        fakes=fakes,
        settings=settings,
        fetcher_clock=clock,
    )
    _troca_esperas_reais(world, monkeypatch)
    return world


def _troca_esperas_reais(world: T4World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Esperas reais não acontecem: cada espera > 0 é anotada em `real_sleeps`."""
    sono_assincrono = asyncio.sleep

    async def sleep_falso(delay: float, result: object = None) -> object:
        if delay > 0:
            world.real_sleeps.append(delay)
        return await sono_assincrono(0, result)

    def sleep_falso_sincrono(seconds: float) -> None:
        if seconds > 0:
            world.real_sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", sleep_falso)
    monkeypatch.setattr(time, "sleep", sleep_falso_sincrono)


_RESPOSTAS_DNS = {
    "NXDOMAIN": DnsStatus.NXDOMAIN,
    "sem endereços": DnsStatus.NO_ADDRESS,
    "timeout": DnsStatus.TEMPORARY_ERROR,
}


@given(parsers.re(r'o CRAWLER_USER_AGENT "(?P<ua>[^"]*)"'))
def _dado_user_agent(ua: str, t4: T4World) -> None:
    t4.settings.crawler_user_agent = ua


@given("a política de IP de teste que aceita as faixas de documentação")
def _dado_politica_teste(t4: T4World) -> None:
    t4.ip_policy = IpPolicy(allow_documentation_ranges=True)


@given("a política de IP de produção")
def _dado_politica_producao(t4: T4World) -> None:
    t4.ip_policy = IpPolicy()


@given(parsers.re(r'o DNS falso resolve "(?P<host>[^"]*)" para (?P<ips>"[^"]*"(?: e "[^"]*")*)'))
def _dado_dns_resolve(host: str, ips: str, t4: T4World) -> None:
    enderecos = tuple(re.findall(r'"([^"]*)"', ips))
    t4.fakes.dns.add_host(host, enderecos)
    t4.dns_ips[host] = enderecos
    # R16: `www.X` que resolve para o mesmo IP de um site já servido é o mesmo site.
    bare = host.removeprefix("www.")
    if bare != host and t4.dns_ips.get(bare) == enderecos:
        t4.net.mirror_host(enderecos[0], bare, host)


@given(
    parsers.re(
        r'o DNS falso responde (?P<resposta>NXDOMAIN|sem endereços|timeout) para "(?P<host>[^"]*)"'
    )
)
def _dado_dns_responde(resposta: str, host: str, t4: T4World) -> None:
    t4.fakes.dns.set_host_status(host, _RESPOSTAS_DNS[resposta])


@given(
    parsers.re(
        r'o DNS falso responde "(?P<ip1>[^"]*)" na primeira consulta de "(?P<host>[^"]*)" '
        r'e "(?P<ip2>[^"]*)" nas seguintes'
    )
)
def _dado_dns_sequencia(ip1: str, host: str, ip2: str, t4: T4World) -> None:
    t4.fakes.dns.add_host_sequence(host, [(ip1,), (ip2,)])
    t4.dns_ips[host] = (ip1,)


@given("o robots.txt de todo host responde 404")
def _dado_robots_todo_host(t4: T4World) -> None:
    t4.net.robots(None, status(404, **{"Content-Type": "text/plain"}))


@given(
    parsers.re(
        r'o robots.txt de "(?P<host>[^"]*)" proíbe "(?P<caminho>[^"]*)" para todos os agentes'
    )
)
def _dado_robots_proibe(host: str, caminho: str, t4: T4World) -> None:
    corpo = f"User-agent: *\nDisallow: {caminho}\n"
    t4.net.robots(host, html(corpo, content_type="text/plain"))


@given(parsers.re(r'o robots.txt de "(?P<host>[^"]*)" responde (?P<codigo>\d{3})$'))
def _dado_robots_status(host: str, codigo: str, t4: T4World) -> None:
    t4.net.robots(host, status(int(codigo)))


@given(
    parsers.re(r'o robots.txt de "(?P<host>[^"]*)" responde 302 com Location "(?P<destino>[^"]*)"')
)
def _dado_robots_redireciona(host: str, destino: str, t4: T4World) -> None:
    t4.net.robots(host, redirect(destino, status=302))


@given(parsers.re(r'o robots.txt de "(?P<host>[^"]*)" é a fixture "(?P<nome>[^"]*)"'))
def _dado_robots_fixture(host: str, nome: str, t4: T4World) -> None:
    corpo = (FIXTURES_T4 / nome).read_text(encoding="utf-8")
    t4.net.robots(host, html(corpo, content_type="text/plain"))


@given(parsers.re(r'"(?P<origem>[^"]*)" redireciona para "(?P<destino>[^"]*)"'))
def _dado_redireciona(origem: str, destino: str, t4: T4World) -> None:
    partes = urlsplit(origem)
    host = partes.hostname or ""
    t4.net.serve(
        t4.dns_ips[host][0],
        host,
        redirect(destino, status=301),
        path=partes.path or "/",
        scheme=partes.scheme,
    )


@given(parsers.re(r'o servidor em "(?P<ip>[^"]*)" (?P<resto>.+)'))
def _dado_servidor(ip: str, resto: str, t4: T4World) -> None:
    interpreta(resto, ip, t4.net)


@given(parsers.re(r'o transporte informa que o endereço remoto da conexão é "(?P<ip>[^"]*)"'))
def _mas_endereco_remoto(ip: str, t4: T4World) -> None:
    t4.net.force_server_addr(ip)


@given(
    parsers.re(r'as variáveis de ambiente HTTP_PROXY e HTTPS_PROXY apontam para "(?P<url>[^"]*)"')
)
def _dado_proxy(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for nome in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(nome, url)
        monkeypatch.setenv(nome.lower(), url)


@then("nenhuma consulta DNS foi feita")
def _entao_sem_consulta_dns(t4: T4World) -> None:
    assert t4.fakes.dns.host_calls == []
    assert t4.fakes.dns.mx_calls == []


@then("nenhuma requisição HTTP foi feita")
def _entao_sem_requisicao_http(t4: T4World) -> None:
    assert t4.net.sent == []


@then("nenhum sleep real foi executado")
def _entao_sem_sleep_real(t4: T4World) -> None:
    assert t4.real_sleeps == []


# --- Steps comuns de site (T4-19): usados por robots_e_crawl e etapa_contacts ----------


def _ip_do_host(t4: T4World, host: str) -> str:
    return t4.dns_ips[host][0]


def _serve_url(t4: T4World, url: str, reply: Reply) -> None:
    partes = urlsplit(url)
    host = partes.hostname or ""
    t4.net.serve(
        _ip_do_host(t4, host),
        host,
        reply,
        path=partes.path or "/",
        scheme=partes.scheme,
    )


def _reply_de_fixture(nome: str) -> Reply:
    """200 com o arquivo bruto da fixture: bytes sem decodificar, para as maliciosas."""
    arquivo = FIXTURES_T4 / nome
    if not arquivo.exists():
        # spec §9: as fixtures de site ficam em tests/fixtures/t4/sites/<site>/
        arquivo = FIXTURES_T4 / "sites" / nome
    corpo = arquivo.read_bytes()
    return Reply(status=200, headers={"content-type": "text/html; charset=utf-8"}, chunks=(corpo,))


def _serve_fixture_nos_dois_esquemas(t4: T4World, host: str, caminho: str, nome: str) -> None:
    reply = _reply_de_fixture(nome)
    for esquema in _ESQUEMAS_DO_SITE:
        t4.net.serve(_ip_do_host(t4, host), host, reply, path=caminho, scheme=esquema)


def _reply_de_status_ou_timeout(texto: str) -> Reply:
    if texto == "timeout":
        return Reply(raises=httpx.ReadTimeout(""))
    return status(int(texto.removeprefix("status ")))


def _reply_robots(forma: str) -> Reply:
    if forma == "timeout":
        return Reply(raises=httpx.ReadTimeout(""))
    if (corpo := re.fullmatch(r"corpo de (\d+) bytes", forma)) is not None:
        return Reply(
            status=200,
            headers={"content-type": "text/plain"},
            chunks=(b"a" * int(corpo.group(1)),),
        )
    if forma.endswith("com corpo vazio"):
        return Reply(status=200, headers={"content-type": "text/plain"}, chunks=())
    if forma.endswith("com Content-Type text/html"):
        return html(content_type="text/html")
    return status(int(forma.split()[1]))


def _caminho_de(sent: Sent) -> str:
    return sent.path.split("?", 1)[0]


@given(parsers.re(r'o site "(?P<host>[^"]*)" serve as páginas da fixture "(?P<nome>[^"]*)"'))
def _dado_site_serve_paginas(host: str, nome: str, t4: T4World) -> None:
    ip = _ip_do_host(t4, host)
    for caminho, corpo in rotas_do_site(SITES_T4 / nome).items():
        for esquema in _ESQUEMAS_DO_SITE:
            t4.net.serve(ip, host, html(corpo), path=caminho, scheme=esquema)
    # o resto do host responde 404: rota sem caminho nem esquema, de menor prioridade
    t4.net.serve(ip, host, status(404))


@given(parsers.re(r'a home de "(?P<host>[^"]*)" é a fixture "(?P<nome>[^"]*)"'))
def _dado_home_e_fixture(host: str, nome: str, t4: T4World) -> None:
    _serve_fixture_nos_dois_esquemas(t4, host, "/", nome)
    # as demais páginas da mesma pasta da fixture (ex.: `/p/17`) também são servidas
    pasta = (SITES_T4 / nome).parent
    if pasta != SITES_T4 and pasta.is_dir():
        for caminho, corpo in rotas_do_site(pasta).items():
            if caminho != "/":
                for esquema in _ESQUEMAS_DO_SITE:
                    t4.net.serve(
                        _ip_do_host(t4, host), host, html(corpo), path=caminho, scheme=esquema
                    )


@given(
    parsers.re(r'a página "(?P<caminho>[^"]*)" de "(?P<host>[^"]*)" é a fixture "(?P<nome>[^"]*)"')
)
def _dado_pagina_e_fixture(caminho: str, host: str, nome: str, t4: T4World) -> None:
    _serve_fixture_nos_dois_esquemas(t4, host, caminho, nome)


@given(parsers.re(r'"(?P<url>[^"]*)" responde status (?P<codigo>\d{3})$'))
def _dado_url_status(url: str, codigo: str, t4: T4World) -> None:
    _serve_url(t4, url, status(int(codigo)))


@given(parsers.re(r'"(?P<url>[^"]*)" responde com Content-Type "(?P<tipo>[^"]*)"'))
def _dado_url_content_type(url: str, tipo: str, t4: T4World) -> None:
    _serve_url(t4, url, html(content_type=tipo))


@given(
    parsers.re(
        r'"(?P<primeira>[^"]*)" e "(?P<segunda>[^"]*)" '
        r"respondem (?P<resposta>status \d{3}|timeout)$"
    )
)
def _dado_dois_urls_respondem(primeira: str, segunda: str, resposta: str, t4: T4World) -> None:
    for url in (primeira, segunda):
        _serve_url(t4, url, _reply_de_status_ou_timeout(resposta))


@given(parsers.re(r'"(?P<url>[^"]*)" falha na conexão$'))
def _dado_url_falha_na_conexao(url: str, t4: T4World) -> None:
    _serve_url(t4, url, Reply(raises=httpx.ConnectError("")))


@given(parsers.re(r'"(?P<url>[^"]*)" responde a fixture "(?P<nome>[^"]*)"'))
def _dado_url_responde_fixture(url: str, nome: str, t4: T4World) -> None:
    _serve_url(t4, url, _reply_de_fixture(nome))


@given(
    parsers.re(
        r'"(?P<url>[^"]*)" redireciona para uma URL de "(?P<host>[^"]*)" '
        r"com caminho de (?P<n>\d+) caracteres"
    )
)
def _dado_redireciona_caminho_longo(url: str, host: str, n: str, t4: T4World) -> None:
    caminho = "/" + "a" * (int(n) - 1)
    esquema = urlsplit(url).scheme
    _serve_url(t4, url, redirect(f"{esquema}://{host}{caminho}", status=301))
    t4.net.serve(_ip_do_host(t4, host), host, html(), path=caminho, scheme=esquema)


@given(parsers.re(r"MAX_PAGES_PER_DOMAIN é (?P<n>\d+)$"))
def _dado_max_paginas(n: str, t4: T4World) -> None:
    t4.settings.max_pages_per_domain = int(n)


@given(parsers.re(r"DOMAIN_TTL_DAYS é (?P<n>\d+)$"))
def _dado_ttl_dias(n: str, t4: T4World) -> None:
    t4.settings.domain_ttl_days = int(n)


@given(
    parsers.re(
        r'o robots.txt de "(?P<host>[^"]*)" responde '
        r"(?P<forma>status \d{3} com corpo vazio|status \d{3} com Content-Type text/html"
        r"|status \d{3}|timeout|corpo de \d+ bytes)$"
    )
)
def _dado_robots_forma(host: str, forma: str, t4: T4World) -> None:
    t4.net.robots(host, _reply_robots(forma))


@then(parsers.re(r'nenhuma requisição HTTP foi para o caminho "(?P<caminho>[^"]*)"'))
def _entao_nenhuma_requisicao_no_caminho(caminho: str, t4: T4World) -> None:
    assert all(_caminho_de(s) != caminho for s in t4.net.sent)


@then(parsers.re(r'nenhuma requisição HTTP foi para o host "(?P<host>[^"]*)"'))
def _entao_nenhuma_requisicao_no_host(host: str, t4: T4World) -> None:
    assert all(s.host != host for s in t4.net.sent)


@then(
    parsers.re(
        r'exatamente (?P<n>\d+) requisição HTTP foi feita para o caminho "(?P<caminho>[^"]*)"'
    )
)
def _entao_n_requisicoes_no_caminho(n: str, caminho: str, t4: T4World) -> None:
    assert sum(1 for s in t4.net.sent if _caminho_de(s) == caminho) == int(n)


@then(parsers.re(r'nenhuma consulta DNS foi feita para "(?P<host>[^"]*)"'))
def _entao_sem_consulta_dns_para(host: str, t4: T4World) -> None:
    assert t4.fakes.dns.host_calls.count(host) == 0


@pytest.fixture(autouse=True)
def _html_em_linha() -> Iterator[None]:
    """R29: nos testes o trabalho sobre HTML roda em linha; o processo filho tem testes próprios."""
    html_worker.use_inline(True)
    yield
    html_worker.use_inline(False)


# --- Ação e verificações do crawl (T4-20; usadas por robots_e_crawl e home_www) ----------


def _caminho_da_url(url: str) -> str:
    return urlsplit(url).path or "/"


def _host_da_url(url: str) -> str:
    return urlsplit(url).hostname or ""


def _contatos_da_pagina(pagina: CrawledPage) -> tuple[SiteContact, ...]:
    resultado = extract_contacts(
        pagina.html,
        page_url=pagina.url,
        page_kind=pagina.kind,
        site_fqdn=_host_da_url(pagina.url),
        captured_at=pagina.fetched_at,
    )
    return resultado.contacts


def _paginas_do_resultado(t4: T4World) -> tuple[CrawledPage, ...]:
    assert t4.crawl is not None, "nenhum crawl foi concluído"
    paginas: tuple[CrawledPage, ...] = t4.crawl.pages
    return paginas


@when(parsers.re(r'o crawler percorre o domínio "(?P<fqdn>[^"]*)"(?: com o relógio falso)?'))
def _quando_crawler_percorre(fqdn: str, t4: T4World, run: RunFn) -> None:
    crawler = DomainCrawler(fetcher=t4.fetcher(), settings=t4.settings)
    try:
        t4.crawl = run(crawler.crawl(fqdn))
    except NotImplementedError:
        raise
    except Exception as erro:
        t4.error = erro


@then(parsers.re(r"o resultado do crawl é (?P<status>[A-Z_]+)$"))
def _entao_crawl_status(status: str, t4: T4World) -> None:
    assert t4.crawl is not None, "nenhum crawl foi concluído"
    assert t4.crawl.status == CrawlStatus(status)


@then(parsers.re(r'os contatos de "(?P<caminho>[^"]*)" foram extraídos'))
def _entao_crawl_contatos_extraidos(caminho: str, t4: T4World) -> None:
    paginas = [p for p in _paginas_do_resultado(t4) if _caminho_da_url(p.url) == caminho]
    assert paginas, f'a página "{caminho}" não está no resultado'
    assert _contatos_da_pagina(paginas[0]), f'nenhum contato em "{caminho}"'
