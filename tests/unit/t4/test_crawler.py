"""R15–R20: DomainCrawler sobre FakePageFetcher (puro, sem rede).

O crawler só conhece o protocolo PageFetcher: aqui ele recebe o fake da Fase 0 com FetchedPage
prontos. Nenhum teste abre socket, consulta DNS ou usa o SafeHttpFetcher.
"""

from __future__ import annotations

import asyncio

import pytest

from app.core.errors import ConfigError
from app.core.settings import Settings
from app.domain.enums import FetchStatus, PageKind
from app.domain.models import FetchedPage
from app.providers.fakes import FakePageFetcher
from app.services.crawling.crawler import CrawlResult, CrawlStatus, DomainCrawler

FQDN = "empresa.example"
HOME = f"https://{FQDN}/"
HOME_HTTP = f"http://{FQDN}/"
HOME_WWW = "https://www.empresa.example/"
HTML_HOME = "<html><body><p>Empresa Exemplo Ltda, atendimento de qualidade.</p></body></html>"
# R19 (D4-3): limite de MAX_URL_LENGTH para a URL final, sem query e sem fragmento.
LIMITE_DE_URL = 300


@pytest.fixture
def fetcher() -> FakePageFetcher:
    return FakePageFetcher()


async def _crawl(fetcher: FakePageFetcher, settings: Settings) -> CrawlResult:
    return await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)


def _url_com_tamanho(tamanho: int) -> str:
    """URL do site com exatamente `tamanho` caracteres, só caminho (sem query nem fragmento)."""
    prefixo = f"https://{FQDN}/"
    return prefixo + "p" * (tamanho - len(prefixo))


# --- R19: a home decide o resultado do crawl, por FetchStatus ---------------------------------


async def test_home_ok_aproveita_a_home_e_conta_a_pagina(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, HTML_HOME)

    resultado = await _crawl(fetcher, settings)

    assert resultado.status is CrawlStatus.CRAWLED
    assert [p.url for p in resultado.pages] == [HOME]
    assert resultado.counters["pages_fetched"] == 1
    assert fetcher.calls == [HOME]


@pytest.mark.parametrize(
    ("status", "http_status", "esperado"),
    [
        (FetchStatus.BLOCKED_ROBOTS, None, CrawlStatus.ROBOTS_DISALLOWED),
        (FetchStatus.BLOCKED_SSRF, None, CrawlStatus.HOME_UNAVAILABLE),
        (FetchStatus.TOO_LARGE, None, CrawlStatus.HOME_UNAVAILABLE),
        (FetchStatus.UNSUPPORTED_MIME, None, CrawlStatus.HOME_UNAVAILABLE),
        (FetchStatus.TOO_MANY_REDIRECTS, None, CrawlStatus.HOME_UNAVAILABLE),
        (FetchStatus.HTTP_ERROR, 404, CrawlStatus.HOME_UNAVAILABLE),
        (FetchStatus.HTTP_ERROR, 403, CrawlStatus.HOME_UNAVAILABLE),
        (FetchStatus.HTTP_ERROR, 503, CrawlStatus.TEMPORARY_FAILURE),
        (FetchStatus.HTTP_ERROR, 429, CrawlStatus.TEMPORARY_FAILURE),
    ],
)
async def test_falha_da_home_decide_o_status_sem_trocar_de_origem(
    fetcher: FakePageFetcher,
    settings: Settings,
    status: FetchStatus,
    http_status: int | None,
    esperado: CrawlStatus,
) -> None:
    fetcher.add_status(HOME, status, http_status=http_status)

    resultado = await _crawl(fetcher, settings)

    assert resultado.status is esperado
    assert resultado.pages == ()
    assert fetcher.calls == [HOME]


async def test_network_error_na_home_https_tenta_http_uma_vez(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.NETWORK_ERROR)
    fetcher.add_html(HOME_HTTP, HTML_HOME)

    resultado = await _crawl(fetcher, settings)

    # o www. vem antes da troca de esquema (2026-12-23); aqui ele não serve, então vale o http
    assert fetcher.calls == [HOME, HOME_WWW, HOME_HTTP]
    assert resultado.status is CrawlStatus.CRAWLED


async def test_network_error_nas_duas_origens_e_falha_temporaria(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.NETWORK_ERROR)
    fetcher.add_status(HOME_HTTP, FetchStatus.NETWORK_ERROR)

    resultado = await _crawl(fetcher, settings)

    assert fetcher.calls == [HOME, HOME_WWW, HOME_HTTP]
    assert resultado.status is CrawlStatus.TEMPORARY_FAILURE


async def test_timeout_na_home_https_tenta_www_mas_nao_troca_de_origem(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.TIMEOUT)
    fetcher.add_html(HOME_HTTP, HTML_HOME)

    resultado = await _crawl(fetcher, settings)

    assert fetcher.calls == [HOME, HOME_WWW]
    assert resultado.status is CrawlStatus.TEMPORARY_FAILURE


# --- R19 (decisão do dono, 2026-12-23): tentativa em www. da home ------------------------------


async def test_www_ok_apos_timeout_da_home_vira_a_home(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.TIMEOUT)
    fetcher.add_html(HOME_WWW, HTML_HOME)

    resultado = await _crawl(fetcher, settings)

    assert fetcher.calls == [HOME, HOME_WWW]
    assert resultado.status is CrawlStatus.CRAWLED
    assert [p.url for p in resultado.pages] == [HOME_WWW]


async def test_www_ok_apos_network_error_da_home_vira_a_home_sem_tentar_http(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.NETWORK_ERROR)
    fetcher.add_html(HOME_WWW, HTML_HOME)
    fetcher.add_html(HOME_HTTP, HTML_HOME)

    resultado = await _crawl(fetcher, settings)

    assert fetcher.calls == [HOME, HOME_WWW]
    assert resultado.status is CrawlStatus.CRAWLED
    assert [p.url for p in resultado.pages] == [HOME_WWW]


async def test_www_404_apos_network_error_deixa_valer_a_tentativa_em_http(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.NETWORK_ERROR)
    fetcher.add_status(HOME_WWW, FetchStatus.HTTP_ERROR, http_status=404)
    fetcher.add_html(HOME_HTTP, HTML_HOME)

    resultado = await _crawl(fetcher, settings)

    assert fetcher.calls == [HOME, HOME_WWW, HOME_HTTP]
    assert resultado.status is CrawlStatus.CRAWLED
    assert [p.url for p in resultado.pages] == [HOME_HTTP]


async def test_www_com_falha_apos_timeout_e_falha_temporaria_sem_http(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.TIMEOUT)
    fetcher.add_status(HOME_WWW, FetchStatus.TIMEOUT)
    fetcher.add_html(HOME_HTTP, HTML_HOME)

    resultado = await _crawl(fetcher, settings)

    assert fetcher.calls == [HOME, HOME_WWW]
    assert resultado.status is CrawlStatus.TEMPORARY_FAILURE


async def test_nas_tres_chamadas_falhando_a_ordem_e_https_www_http(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.NETWORK_ERROR)
    fetcher.add_status(HOME_WWW, FetchStatus.NETWORK_ERROR)
    fetcher.add_status(HOME_HTTP, FetchStatus.NETWORK_ERROR)

    resultado = await _crawl(fetcher, settings)

    assert fetcher.calls == [HOME, HOME_WWW, HOME_HTTP]
    assert resultado.status is CrawlStatus.TEMPORARY_FAILURE


@pytest.mark.parametrize(
    ("status", "http_status", "esperado"),
    [
        (FetchStatus.HTTP_ERROR, 404, CrawlStatus.HOME_UNAVAILABLE),
        (FetchStatus.HTTP_ERROR, 503, CrawlStatus.TEMPORARY_FAILURE),
    ],
)
async def test_erro_definitivo_ou_503_na_home_nao_chama_www(
    fetcher: FakePageFetcher,
    settings: Settings,
    status: FetchStatus,
    http_status: int,
    esperado: CrawlStatus,
) -> None:
    fetcher.add_status(HOME, status, http_status=http_status)
    fetcher.add_html(HOME_WWW, HTML_HOME)

    resultado = await _crawl(fetcher, settings)

    assert fetcher.calls == [HOME]
    assert resultado.status is esperado


async def test_retry_after_da_home_e_repassado_em_falha_temporaria(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_status(HOME, FetchStatus.HTTP_ERROR, http_status=429, retry_after_seconds=30.0)

    resultado = await _crawl(fetcher, settings)

    assert resultado.status is CrawlStatus.TEMPORARY_FAILURE
    assert resultado.retry_after_seconds == 30.0


async def test_home_que_termina_fora_do_site_e_home_indisponivel(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, HTML_HOME, final_url="https://outra-empresa.example/")

    resultado = await _crawl(fetcher, settings)

    assert resultado.status is CrawlStatus.HOME_UNAVAILABLE
    assert resultado.pages == ()
    assert resultado.counters["pages_offsite_discarded"] == 1


async def test_home_com_url_final_de_301_caracteres_e_home_indisponivel(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, HTML_HOME, final_url=_url_com_tamanho(LIMITE_DE_URL + 1))

    resultado = await _crawl(fetcher, settings)

    assert resultado.status is CrawlStatus.HOME_UNAVAILABLE
    assert resultado.pages == ()
    assert resultado.counters["pages_failed"] == 1


async def test_home_com_url_final_de_300_caracteres_e_aceita(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, HTML_HOME, final_url=_url_com_tamanho(LIMITE_DE_URL))

    resultado = await _crawl(fetcher, settings)

    assert resultado.status is CrawlStatus.CRAWLED


async def test_home_redirecionada_para_www_e_aceita(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, HTML_HOME, final_url=HOME_WWW)

    resultado = await _crawl(fetcher, settings)

    assert resultado.status is CrawlStatus.CRAWLED
    assert [p.url for p in resultado.pages] == [HOME_WWW]


@pytest.mark.parametrize(("needs_js", "esperado"), [(True, True), (False, False)])
async def test_needs_js_do_resultado_vem_da_home(
    fetcher: FakePageFetcher, settings: Settings, needs_js: bool, esperado: bool
) -> None:
    fetcher.add_html(HOME, HTML_HOME, needs_js=needs_js)

    resultado = await _crawl(fetcher, settings)

    assert resultado.needs_js is esperado


async def test_url_da_pagina_nao_tem_query_nem_fragmento(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, HTML_HOME, final_url=f"https://{FQDN}/?sessao=1#topo")

    resultado = await _crawl(fetcher, settings)

    assert [p.url for p in resultado.pages] == [HOME]


async def test_configerror_do_fetcher_atravessa_o_crawler(settings: Settings) -> None:
    class FetcherSemUserAgent:
        async def fetch(self, url: str) -> FetchedPage:
            raise ConfigError("", error_code="FETCH_USER_AGENT_NOT_CONFIGURED")

    with pytest.raises(ConfigError) as excinfo:
        await DomainCrawler(fetcher=FetcherSemUserAgent(), settings=settings).crawl(FQDN)

    assert excinfo.value.code == "FETCH_USER_AGENT_NOT_CONFIGURED"


async def test_repr_do_resultado_nao_contem_o_html(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, "<p>trecho-sigiloso-4471</p>")

    resultado = await _crawl(fetcher, settings)

    assert resultado.pages
    assert "trecho-sigiloso-4471" not in repr(resultado)
    assert "trecho-sigiloso-4471" not in repr(resultado.pages[0])


# --- R15, R17, R19 (secundárias): seleção pela home, limites e falhas das demais páginas -------

LINKS_DA_HOME = (
    '<a href="/trabalhe-conosco">Trabalhe conosco</a>'
    '<a href="/sobre-nos">Sobre nós</a>'
    '<a href="/atendimento">Atendimento</a>'
    '<a href="/contato">Fale conosco</a>'
)
HOME_COM_LINKS = f"<html><body>{LINKS_DA_HOME}</body></html>"
CONTATO = f"https://{FQDN}/contato"
ATENDIMENTO = f"https://{FQDN}/atendimento"
SOBRE = f"https://{FQDN}/sobre-nos"
TRABALHE = f"https://{FQDN}/trabalhe-conosco"
HTML_SECUNDARIA = "<html><body><p>Página secundária de teste.</p></body></html>"


def _com_home_e_links(fetcher: FakePageFetcher) -> None:
    """Home com os quatro links e as quatro páginas OK; cada teste sobrescreve a sua."""
    fetcher.add_html(HOME, HOME_COM_LINKS)
    for url in (CONTATO, ATENDIMENTO, SOBRE, TRABALHE):
        fetcher.add_html(url, HTML_SECUNDARIA)


def _paths(resultado: CrawlResult) -> list[str]:
    return [p.url.removeprefix(f"https://{FQDN}") for p in resultado.pages]


async def test_visita_na_ordem_de_categoria_e_nao_na_ordem_do_html(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    _com_home_e_links(fetcher)
    for url in (CONTATO, ATENDIMENTO, SOBRE, TRABALHE):
        fetcher.add_html(url, HTML_SECUNDARIA)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert [p.kind for p in resultado.pages] == [
        PageKind.HOME,
        PageKind.CONTACT,
        PageKind.SUPPORT,
        PageKind.ABOUT,
        PageKind.CAREERS,
    ]
    assert fetcher.calls == [HOME, CONTATO, ATENDIMENTO, SOBRE, TRABALHE]
    assert resultado.counters["pages_fetched"] == 5


async def test_privacidade_so_e_visitada_quando_pedida(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    privacidade = f"https://{FQDN}/politica-de-privacidade"
    fetcher.add_html(HOME, '<a href="/politica-de-privacidade">Privacidade</a>')
    fetcher.add_html(privacidade, HTML_SECUNDARIA)
    crawler = DomainCrawler(fetcher=fetcher, settings=settings)

    padrao = await crawler.crawl(FQDN)
    assert privacidade not in fetcher.calls

    fetcher.reset()
    fetcher.add_html(HOME, '<a href="/politica-de-privacidade">Privacidade</a>')
    fetcher.add_html(privacidade, HTML_SECUNDARIA)
    pedida = await crawler.crawl(FQDN, kinds=(PageKind.HOME, PageKind.PRIVACY))

    assert padrao.pages[0].kind is PageKind.HOME
    assert [p.kind for p in pedida.pages] == [PageKind.HOME, PageKind.PRIVACY]
    assert fetcher.calls == [HOME, privacidade]


async def test_secundaria_bloqueada_por_robots_so_conta_como_bloqueada(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    _com_home_e_links(fetcher)
    fetcher.add_status(CONTATO, FetchStatus.BLOCKED_ROBOTS)
    fetcher.add_html(ATENDIMENTO, HTML_SECUNDARIA)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert resultado.status is CrawlStatus.CRAWLED
    assert resultado.counters["pages_robots_blocked"] == 1
    assert resultado.counters["pages_failed"] == 0
    assert ATENDIMENTO in fetcher.calls


@pytest.mark.parametrize(
    ("status", "http_status"),
    [
        (FetchStatus.TIMEOUT, None),
        (FetchStatus.NETWORK_ERROR, None),
        (FetchStatus.HTTP_ERROR, 500),
        (FetchStatus.HTTP_ERROR, 404),
        (FetchStatus.UNSUPPORTED_MIME, None),
        (FetchStatus.BLOCKED_SSRF, None),
        (FetchStatus.TOO_LARGE, None),
        (FetchStatus.TOO_MANY_REDIRECTS, None),
    ],
)
async def test_outra_falha_secundaria_conta_pages_failed_e_o_crawl_segue(
    fetcher: FakePageFetcher,
    settings: Settings,
    status: FetchStatus,
    http_status: int | None,
) -> None:
    _com_home_e_links(fetcher)
    fetcher.add_status(CONTATO, status, http_status=http_status)
    fetcher.add_html(ATENDIMENTO, HTML_SECUNDARIA)
    fetcher.add_html(SOBRE, HTML_SECUNDARIA)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert resultado.status is CrawlStatus.CRAWLED
    assert resultado.counters["pages_failed"] == 1
    assert resultado.counters["pages_robots_blocked"] == 0
    assert _paths(resultado) == ["/", "/atendimento", "/sobre-nos", "/trabalhe-conosco"]
    assert fetcher.calls[-1] == TRABALHE


async def test_429_em_secundaria_para_as_restantes_e_aproveita_o_lido(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    _com_home_e_links(fetcher)
    fetcher.add_html(CONTATO, HTML_SECUNDARIA)
    fetcher.add_status(ATENDIMENTO, FetchStatus.HTTP_ERROR, http_status=429)
    fetcher.add_html(SOBRE, HTML_SECUNDARIA)
    fetcher.add_html(TRABALHE, HTML_SECUNDARIA)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert resultado.status is CrawlStatus.CRAWLED
    assert fetcher.calls == [HOME, CONTATO, ATENDIMENTO]
    assert _paths(resultado) == ["/", "/contato"]
    assert resultado.counters["pages_failed"] == 1


async def test_secundaria_redirecionada_para_fora_e_descartada(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    _com_home_e_links(fetcher)
    fetcher.add_html(CONTATO, HTML_SECUNDARIA, final_url="https://outra-empresa.example/contato")
    fetcher.add_html(ATENDIMENTO, HTML_SECUNDARIA)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert resultado.counters["pages_offsite_discarded"] == 1
    assert resultado.counters["pages_failed"] == 0
    assert all("outra-empresa" not in p.url for p in resultado.pages)
    assert ATENDIMENTO in fetcher.calls


async def test_url_final_secundaria_de_301_caracteres_e_descartada(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    _com_home_e_links(fetcher)
    fetcher.add_html(CONTATO, HTML_SECUNDARIA, final_url=_url_com_tamanho(LIMITE_DE_URL + 1))
    fetcher.add_html(ATENDIMENTO, HTML_SECUNDARIA)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert resultado.status is CrawlStatus.CRAWLED
    assert resultado.counters["pages_failed"] == 1
    assert resultado.counters["pages_fetched"] == 4
    assert all(len(p.url) <= LIMITE_DE_URL for p in resultado.pages)
    assert ATENDIMENTO in fetcher.calls


async def test_url_final_secundaria_de_300_caracteres_e_aceita(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    _com_home_e_links(fetcher)
    fetcher.add_html(CONTATO, HTML_SECUNDARIA, final_url=_url_com_tamanho(LIMITE_DE_URL))

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert resultado.counters["pages_failed"] == 0
    assert any(len(p.url) == LIMITE_DE_URL for p in resultado.pages)


async def test_query_nao_conta_no_limite_de_url_final(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    caminho = "/" + "a" * 249
    _com_home_e_links(fetcher)
    fetcher.add_html(CONTATO, HTML_SECUNDARIA, final_url=f"https://{FQDN}{caminho}?{'q' * 100}")

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert resultado.counters["pages_failed"] == 0
    assert f"https://{FQDN}{caminho}" in [p.url for p in resultado.pages]


async def test_limite_conta_home_falhas_e_descartadas(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    _com_home_e_links(fetcher)
    fetcher.add_status(CONTATO, FetchStatus.HTTP_ERROR, http_status=500)
    fetcher.add_html(ATENDIMENTO, HTML_SECUNDARIA, final_url="https://outra-empresa.example/")

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN, max_pages=3)

    assert fetcher.calls == [HOME, CONTATO, ATENDIMENTO]
    assert resultado.counters["pages_failed"] == 1
    assert resultado.counters["pages_offsite_discarded"] == 1


@pytest.mark.parametrize(
    ("max_pages", "configurado", "esperadas"),
    [(None, 2, 2), (10, 2, 2), (1, 5, 1), (3, 5, 3), (None, 5, 5)],
)
async def test_limite_e_o_menor_entre_max_pages_e_a_configuracao(
    fetcher: FakePageFetcher,
    settings: Settings,
    max_pages: int | None,
    configurado: int,
    esperadas: int,
) -> None:
    _com_home_e_links(fetcher)
    for url in (CONTATO, ATENDIMENTO, SOBRE, TRABALHE):
        fetcher.add_html(url, HTML_SECUNDARIA)
    ajustado = settings.model_copy(update={"max_pages_per_domain": configurado})

    await DomainCrawler(fetcher=fetcher, settings=ajustado).crawl(FQDN, max_pages=max_pages)

    assert len(fetcher.calls) == esperadas


async def test_sem_links_na_home_nao_ha_adivinhacao(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, HTML_HOME)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert fetcher.calls == [HOME]
    assert resultado.status is CrawlStatus.CRAWLED


async def test_home_redirecionada_para_www_resolve_os_links_na_nova_origem(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    fetcher.add_html(HOME, HOME_COM_LINKS, final_url=HOME_WWW)
    fetcher.add_html(f"https://www.{FQDN}/contato", HTML_SECUNDARIA)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert fetcher.calls[:2] == [HOME, f"https://www.{FQDN}/contato"]
    assert resultado.pages[1].url == f"https://www.{FQDN}/contato"


async def test_paginas_sao_buscadas_uma_por_vez(settings: Settings) -> None:
    class FetcherSequencial(FakePageFetcher):
        def __init__(self) -> None:
            super().__init__()
            self.em_curso = 0
            self.maximo_simultaneo = 0

        async def fetch(self, url: str) -> FetchedPage:
            self.em_curso += 1
            self.maximo_simultaneo = max(self.maximo_simultaneo, self.em_curso)
            await asyncio.sleep(0)
            try:
                return await super().fetch(url)
            finally:
                self.em_curso -= 1

    fetcher = FetcherSequencial()
    _com_home_e_links(fetcher)
    for url in (CONTATO, ATENDIMENTO, SOBRE, TRABALHE):
        fetcher.add_html(url, HTML_SECUNDARIA)

    await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert len(fetcher.calls) == 5
    assert fetcher.maximo_simultaneo == 1


async def test_configerror_em_secundaria_atravessa_o_crawler(settings: Settings) -> None:
    class FetcherMalConfigurado(FakePageFetcher):
        async def fetch(self, url: str) -> FetchedPage:
            if url == CONTATO:
                raise ConfigError("", error_code="FETCH_USER_AGENT_NOT_CONFIGURED")
            return await super().fetch(url)

    fetcher = FetcherMalConfigurado()
    _com_home_e_links(fetcher)

    with pytest.raises(ConfigError):
        await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)


# --- R16: a checagem de site vem antes da análise de status -----------------------------------


async def test_secundaria_com_falha_de_rede_fora_do_site_e_descartada_e_nao_falha(
    fetcher: FakePageFetcher, settings: Settings
) -> None:
    """Decisão do orquestrador (R16): URL final fora do site vence o status da página."""
    _com_home_e_links(fetcher)
    fetcher.add_status(CONTATO, FetchStatus.NETWORK_ERROR)
    fetcher._pages[CONTATO] = fetcher._pages[CONTATO].model_copy(
        update={"final_url": "https://outra-empresa.example/contato"}
    )
    fetcher.add_html(ATENDIMENTO, HTML_SECUNDARIA)

    resultado = await DomainCrawler(fetcher=fetcher, settings=settings).crawl(FQDN)

    assert resultado.counters["pages_offsite_discarded"] == 1
    assert resultado.counters["pages_failed"] == 0
    assert all("outra-empresa" not in p.url for p in resultado.pages)
