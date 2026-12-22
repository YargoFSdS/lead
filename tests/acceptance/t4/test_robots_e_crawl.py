"""Steps de `robots_e_crawl.feature` (spec 04 §7.2; plano T4-20).

Os steps de preparação (robots.txt, DNS, site, servidor) ficam em `conftest.py`. Aqui ficam a
ação (`o crawler percorre o domínio`) e as verificações do resultado do `DomainCrawler`.
`NotImplementedError` propaga (o crawl ainda é stub); outra exceção vai para `error`.
"""

from __future__ import annotations

import itertools
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from pytest_bdd import parsers, scenarios, then, when

from app.services.contact_extraction.extractor import SiteContact, extract_contacts
from app.services.crawling.crawler import CrawledPage, CrawlStatus, DomainCrawler
from tests.fixtures.t4.rede import Sent

if TYPE_CHECKING:
    from tests.acceptance.t4.conftest import T4World

RunFn = Callable[[Awaitable[Any]], Any]
ROBOTS = "/robots.txt"
HOME = "/"
LIMITE_DE_URL = 300


def _caminho_de(sent: Sent) -> str:
    return sent.path.split("?", 1)[0]


def _caminho_da_url(url: str) -> str:
    return urlsplit(url).path or "/"


def _host_da_url(url: str) -> str:
    return urlsplit(url).hostname or ""


def _paginas_pedidas(t4: T4World) -> set[str]:
    return {_caminho_de(s) for s in t4.net.pages()}


def _contador(t4: T4World, chave: str) -> int:
    assert t4.crawl is not None, "nenhum crawl foi concluído"
    contagem: int = t4.crawl.counters.get(chave, 0)
    return contagem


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


@then(parsers.re(r'a primeira requisição HTTP foi para o caminho "(?P<caminho>[^"]*)"'))
def _entao_crawl_primeira_requisicao(caminho: str, t4: T4World) -> None:
    assert t4.net.sent, "nenhuma requisição HTTP foi feita"
    assert _caminho_de(t4.net.sent[0]) == caminho


@then(parsers.re(r'a requisição do robots.txt levou o cabeçalho User-Agent "(?P<ua>[^"]*)"'))
def _entao_crawl_ua_do_robots(ua: str, t4: T4World) -> None:
    robots = [s for s in t4.net.sent if _caminho_de(s) == ROBOTS]
    assert robots, "robots.txt não foi requisitado"
    assert robots[0].headers["user-agent"] == ua


@then(
    parsers.re(
        r"o resultado do crawl conta (?P<n>\d+) (?:página bloqueada|páginas bloqueadas) "
        r"por robots"
    )
)
def _entao_crawl_bloqueadas_robots(n: str, t4: T4World) -> None:
    assert _contador(t4, "pages_robots_blocked") == int(n)


@then("as demais páginas selecionadas foram visitadas")
def _entao_crawl_demais_visitadas(t4: T4World) -> None:
    esperadas = {HOME, "/atendimento", "/sobre-nos", "/trabalhe-conosco"}
    assert _paginas_pedidas(t4) == esperadas


@then(parsers.re(r'a única requisição HTTP foi para o caminho "(?P<caminho>[^"]*)"'))
def _entao_crawl_unica_requisicao(caminho: str, t4: T4World) -> None:
    assert [_caminho_de(s) for s in t4.net.sent] == [caminho]


@then(
    parsers.re(
        r'as únicas requisições HTTP foram para os caminhos "(?P<primeiro>[^"]*)" '
        r'e "(?P<segundo>[^"]*)"'
    )
)
def _entao_crawl_unicas_requisicoes(primeiro: str, segundo: str, t4: T4World) -> None:
    assert {_caminho_de(s) for s in t4.net.sent} == {primeiro, segundo}


@then(parsers.re(r"o resultado do crawl é (?P<status>[A-Z_]+)$"))
def _entao_crawl_status(status: str, t4: T4World) -> None:
    assert t4.crawl is not None, "nenhum crawl foi concluído"
    assert t4.crawl.status == CrawlStatus(status)


@then(parsers.re(r"nenhum contato foi extraído$"))
def _entao_crawl_nenhum_contato(t4: T4World) -> None:
    for pagina in _paginas_do_resultado(t4):
        assert _contatos_da_pagina(pagina) == ()


@then(parsers.re(r'nenhum contato foi extraído de "(?P<host>[^"]*)"'))
def _entao_crawl_nenhum_contato_de_host(host: str, t4: T4World) -> None:
    assert all(_host_da_url(p.url) != host for p in _paginas_do_resultado(t4))


@then(parsers.re(r"a home foi visitada$"))
def _entao_crawl_home_visitada(t4: T4World) -> None:
    assert HOME in _paginas_pedidas(t4)


@then(parsers.re(r"houve exatamente (?P<n>\d+) requisição HTTP$"))
def _entao_crawl_n_requisicoes_http(n: str, t4: T4World) -> None:
    assert len(t4.net.sent) == int(n)


@then(
    parsers.re(
        r"o intervalo entre o fim de cada requisição e o início da seguinte "
        r"foi de pelo menos (?P<n>\d+) segundos?"
    )
)
def _entao_crawl_intervalo_minimo(n: str, t4: T4World) -> None:
    assert len(t4.net.sent) >= 2, "não há duas requisições para medir o intervalo"
    for anterior, seguinte in itertools.pairwise(t4.net.sent):
        assert anterior.ended_at is not None
        assert seguinte.started_at - anterior.ended_at >= int(n)


@then(parsers.re(r"as páginas visitadas foram, nesta ordem:"))
def _entao_crawl_paginas_em_ordem(datatable: list[list[str]], t4: T4World) -> None:
    _cabecalho, *linhas = datatable
    esperado = [(caminho, categoria) for caminho, categoria in linhas]
    obtido = [(_caminho_da_url(p.url), p.kind.value) for p in _paginas_do_resultado(t4)]
    assert obtido == esperado


@then(
    parsers.re(r'a página "(?P<caminho>[^"]*)" foi visitada com a categoria (?P<categoria>[A-Z]+)')
)
def _entao_crawl_categoria_da_pagina(caminho: str, categoria: str, t4: T4World) -> None:
    paginas = [p for p in _paginas_do_resultado(t4) if _caminho_da_url(p.url) == caminho]
    assert paginas, f'a página "{caminho}" não está no resultado'
    assert paginas[0].kind.value == categoria


@then(parsers.re(r'nenhuma requisição HTTP foi enviada fora de "(?P<host>[^"]*)"'))
def _entao_crawl_sem_envio_fora(host: str, t4: T4World) -> None:
    assert all(s.host in {host, f"www.{host}"} for s in t4.net.sent)


@then(
    parsers.re(
        r'o robots.txt de "(?P<host>[^"]*)" foi consultado antes de qualquer página desse host'
    )
)
def _entao_crawl_robots_antes_das_paginas(host: str, t4: T4World) -> None:
    do_host = [(i, s) for i, s in enumerate(t4.net.sent) if s.host == host]
    robots = [i for i, s in do_host if _caminho_de(s) == ROBOTS]
    paginas = [i for i, s in do_host if _caminho_de(s) != ROBOTS]
    assert robots, f'o robots.txt de "{host}" não foi consultado'
    assert all(robots[0] < i for i in paginas)


@then(parsers.re(r'os links da home foram seguidos em "(?P<host>[^"]*)"'))
def _entao_crawl_links_seguidos(host: str, t4: T4World) -> None:
    assert any(s.host == host and _caminho_de(s) not in {HOME, ROBOTS} for s in t4.net.sent)


@then(
    parsers.re(
        r"o resultado do crawl conta (?P<n>\d+) "
        r"(?:página descartada|páginas descartadas) por sair do site"
    )
)
def _entao_crawl_descartadas_fora(n: str, t4: T4World) -> None:
    assert _contador(t4, "pages_offsite_discarded") == int(n)


@then(parsers.re(r"nenhuma página do resultado tem URL com mais de 300 caracteres"))
def _entao_crawl_url_curta(t4: T4World) -> None:
    assert all(len(p.url) <= LIMITE_DE_URL for p in _paginas_do_resultado(t4))


@then(parsers.re(r"o resultado do crawl conta (?P<n>\d+) (?:página com falha|páginas com falha)"))
def _entao_crawl_paginas_com_falha(n: str, t4: T4World) -> None:
    assert _contador(t4, "pages_failed") == int(n)


@then(parsers.re(r"no máximo (?P<n>\d+) páginas foram requisitadas, sem contar o robots.txt"))
def _entao_crawl_maximo_paginas(n: str, t4: T4World) -> None:
    assert len(t4.net.pages()) <= int(n)


@then(parsers.re(r"o resultado do crawl marca needs_js$"))
def _entao_crawl_marca_needs_js(t4: T4World) -> None:
    assert t4.crawl is not None, "nenhum crawl foi concluído"
    assert t4.crawl.needs_js is True


@then(parsers.re(r"o resultado do crawl não marca needs_js$"))
def _entao_crawl_nao_marca_needs_js(t4: T4World) -> None:
    assert t4.crawl is not None, "nenhum crawl foi concluído"
    assert t4.crawl.needs_js is False


@then(parsers.re(r"nenhum erro foi levantado$"))
def _entao_crawl_nenhum_erro(t4: T4World) -> None:
    assert t4.error is None, f"erro inesperado: {t4.error!r}"


@then(parsers.re(r'os contatos de "(?P<caminho>[^"]*)" foram extraídos'))
def _entao_crawl_contatos_extraidos(caminho: str, t4: T4World) -> None:
    paginas = [p for p in _paginas_do_resultado(t4) if _caminho_da_url(p.url) == caminho]
    assert paginas, f'a página "{caminho}" não está no resultado'
    assert _contatos_da_pagina(paginas[0]), f'nenhum contato em "{caminho}"'


scenarios("t4/robots_e_crawl.feature")
