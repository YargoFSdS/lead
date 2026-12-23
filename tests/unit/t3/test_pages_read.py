"""R12: links de identidade e leitura das páginas (spec 03 §8, test_pages.py)."""

import pytest

from app.domain.enums import FetchStatus
from app.providers.fakes import FakePageFetcher
from app.services.domain_discovery.pages import (
    HomeRead,
    IdentityPage,
    PageKind,
    PageText,
    ReadStatus,
    find_identity_links,
    read_home,
    read_secondary,
)

HOME_HTML = """
<html><body>
  <a href="/contato">Fale</a>
  <a href="/sobre-nos">Quem</a>
  <a href="/politica-de-privacidade">Privacidade</a>
  <a href="https://outro.example/contato">Externo</a>
  <p>Empresa Exemplo</p>
</body></html>
"""


def _html(title: str, body: str = "texto") -> str:
    return f"<html><head><title>{title}</title></head><body><p>{body}</p></body></html>"


# --- find_identity_links -----------------------------------------------------


def test_home_com_tres_categorias_e_link_externo_ignorado() -> None:
    links = find_identity_links(HOME_HTML, "https://x.example/")
    assert links == [
        (PageKind.CONTACT, "https://x.example/contato"),
        (PageKind.ABOUT, "https://x.example/sobre-nos"),
        (PageKind.PRIVACY, "https://x.example/politica-de-privacidade"),
    ]


def test_dois_links_de_contato_escolhe_o_primeiro() -> None:
    html = '<a href="/contato-1">x</a><a href="/contato-2">y</a>'
    assert find_identity_links(html, "https://x.example/") == [
        (PageKind.CONTACT, "https://x.example/contato-1"),
    ]


def test_link_reconhecido_pelo_texto() -> None:
    html = '<a href="/p/123">Fale conosco</a>'
    assert find_identity_links(html, "https://x.example/") == [
        (PageKind.CONTACT, "https://x.example/p/123"),
    ]


def test_link_de_outro_dominio_registravel_e_ignorado() -> None:
    html = '<a href="https://sub.outro.example/contato">Contato</a>'
    assert find_identity_links(html, "https://x.example/") == []


def test_link_de_subdominio_do_mesmo_dominio_registravel_vale() -> None:
    html = '<a href="https://loja.x.example/contato">Contato</a>'
    assert find_identity_links(html, "https://x.example/") == [
        (PageKind.CONTACT, "https://loja.x.example/contato"),
    ]


@pytest.mark.parametrize("href", ["mailto:a@x.example", "javascript:void(0)", "tel:+5521", "#"])
def test_link_nao_http_e_ignorado(href: str) -> None:
    assert find_identity_links(f'<a href="{href}">Contato</a>', "https://x.example/") == []


# --- read_home ---------------------------------------------------------------


async def test_home_ok_vira_pagina_lida() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_html("https://x.example/", _html("Exemplo"), final_url="https://x.example/?a=1#b")
    home = await read_home(fetcher, "x.example", allow_http_retry=False)
    assert home.status is ReadStatus.READ
    assert home.page is not None
    assert home.page.kind is PageKind.HOME
    assert home.page.url == "https://x.example/"
    assert home.page.text.title == "Exemplo"
    assert home.fetch_status is FetchStatus.OK


async def test_host_www_usa_a_url_www() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_html("https://www.x.example/", _html("Exemplo"))
    home = await read_home(fetcher, "x.example", host="www.x.example", allow_http_retry=False)
    assert home.status is ReadStatus.READ
    assert fetcher.calls == ["https://www.x.example/"]


async def test_network_error_em_https_com_retry_pede_http_e_vale_o_resultado() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.NETWORK_ERROR)
    fetcher.add_html("http://x.example/", _html("Via http"))
    home = await read_home(fetcher, "x.example", allow_http_retry=True)
    assert fetcher.calls == ["https://x.example/", "https://www.x.example/", "http://x.example/"]
    assert home.status is ReadStatus.READ
    assert home.page is not None
    assert home.page.text.title == "Via http"


async def test_network_error_sem_retry_nao_pede_http() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.NETWORK_ERROR)
    home = await read_home(fetcher, "x.example", allow_http_retry=False)
    assert fetcher.calls == ["https://x.example/", "https://www.x.example/"]
    assert home.status is ReadStatus.TRANSIENT


@pytest.mark.parametrize("status", [FetchStatus.TIMEOUT, FetchStatus.HTTP_ERROR])
async def test_timeout_e_http_error_nunca_trocam_de_esquema(status: FetchStatus) -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status(
        "https://x.example/", status, http_status=503 if status is FetchStatus.HTTP_ERROR else None
    )
    await read_home(fetcher, "x.example", allow_http_retry=True)
    assert "http://x.example/" not in fetcher.calls
    assert all(url.startswith("https://") for url in fetcher.calls)


async def test_www_ok_apos_timeout_vale_o_www() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.TIMEOUT)
    fetcher.add_html("https://www.x.example/", _html("Via www"))
    home = await read_home(fetcher, "x.example", allow_http_retry=False)
    assert fetcher.calls == ["https://x.example/", "https://www.x.example/"]
    assert home.status is ReadStatus.READ
    assert home.page is not None
    assert home.page.text.title == "Via www"


async def test_www_ok_apos_network_error_vale_o_www_e_nao_pede_http() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.NETWORK_ERROR)
    fetcher.add_html("https://www.x.example/", _html("Via www"))
    fetcher.add_html("http://x.example/", _html("Via http"))
    home = await read_home(fetcher, "x.example", allow_http_retry=True)
    assert fetcher.calls == ["https://x.example/", "https://www.x.example/"]
    assert home.page is not None
    assert home.page.text.title == "Via www"


async def test_www_404_apos_network_error_com_retry_chama_http_e_vale_o_http() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.NETWORK_ERROR)
    fetcher.add_html("http://x.example/", _html("Via http"))
    home = await read_home(fetcher, "x.example", allow_http_retry=True)
    assert fetcher.calls == ["https://x.example/", "https://www.x.example/", "http://x.example/"]
    assert home.status is ReadStatus.READ
    assert home.page is not None
    assert home.page.text.title == "Via http"


async def test_www_falha_sem_retry_vale_a_primeira() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.NETWORK_ERROR)
    fetcher.add_status("https://www.x.example/", FetchStatus.TIMEOUT, retry_after_seconds=3.0)
    home = await read_home(fetcher, "x.example", allow_http_retry=False)
    assert fetcher.calls == ["https://x.example/", "https://www.x.example/"]
    assert home.status is ReadStatus.TRANSIENT
    assert home.fetch_status is FetchStatus.NETWORK_ERROR
    assert home.retry_after_seconds is None


async def test_www_com_falha_definitiva_nao_vale_e_primeira_timeout_segue() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.TIMEOUT, retry_after_seconds=12.5)
    fetcher.add_status("https://www.x.example/", FetchStatus.UNSUPPORTED_MIME)
    home = await read_home(fetcher, "x.example", allow_http_retry=True)
    assert fetcher.calls == ["https://x.example/", "https://www.x.example/"]
    assert home.status is ReadStatus.TRANSIENT
    assert home.fetch_status is FetchStatus.TIMEOUT
    assert home.retry_after_seconds == 12.5


async def test_http_error_na_primeira_nao_chama_www() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.HTTP_ERROR, http_status=503)
    await read_home(fetcher, "x.example", allow_http_retry=True)
    assert fetcher.calls == ["https://x.example/"]


async def test_home_ok_na_primeira_nao_chama_www() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_html("https://x.example/", _html("Direto"))
    home = await read_home(fetcher, "x.example", allow_http_retry=True)
    assert fetcher.calls == ["https://x.example/"]
    assert home.status is ReadStatus.READ


async def test_host_www_com_timeout_nao_chama_www_de_novo() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://www.x.example/", FetchStatus.TIMEOUT)
    home = await read_home(fetcher, "x.example", host="www.x.example", allow_http_retry=True)
    assert fetcher.calls == ["https://www.x.example/"]
    assert home.status is ReadStatus.TRANSIENT


async def test_host_canonico_igual_ao_fqdn_tenta_www() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", FetchStatus.TIMEOUT)
    fetcher.add_html("https://www.x.example/", _html("Via www"))
    home = await read_home(fetcher, "x.example", host="x.example", allow_http_retry=False)
    assert fetcher.calls == ["https://x.example/", "https://www.x.example/"]
    assert home.status is ReadStatus.READ


@pytest.mark.parametrize(
    ("status", "http_status"),
    [
        (FetchStatus.HTTP_ERROR, 404),
        (FetchStatus.UNSUPPORTED_MIME, None),
        (FetchStatus.BLOCKED_ROBOTS, None),
    ],
)
async def test_falha_definitiva_vira_ilegivel(status: FetchStatus, http_status: int | None) -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status("https://x.example/", status, http_status=http_status)
    home = await read_home(fetcher, "x.example", allow_http_retry=False)
    assert home.status is ReadStatus.UNREADABLE
    assert home.page is None


async def test_needs_js_vira_ilegivel_e_repassa_a_flag() -> None:
    fetcher = FakePageFetcher()
    fetcher.add_html("https://x.example/", _html("SPA"), needs_js=True)
    home = await read_home(fetcher, "x.example", allow_http_retry=False)
    assert home.status is ReadStatus.UNREADABLE
    assert home.needs_js is True


@pytest.mark.parametrize(
    ("status", "http_status"),
    [
        (FetchStatus.HTTP_ERROR, 503),
        (FetchStatus.TIMEOUT, None),
        (FetchStatus.NETWORK_ERROR, None),
    ],
)
async def test_falha_retentavel_vira_transitoria_com_retry_after(
    status: FetchStatus, http_status: int | None
) -> None:
    fetcher = FakePageFetcher()
    fetcher.add_status(
        "https://x.example/", status, http_status=http_status, retry_after_seconds=12.5
    )
    home = await read_home(fetcher, "x.example", allow_http_retry=False)
    assert home.status is ReadStatus.TRANSIENT
    assert home.retry_after_seconds == 12.5


def test_repr_do_home_nao_mostra_o_html() -> None:

    home = HomeRead(
        status=ReadStatus.READ,
        page=None,
        final_url="https://x.example/",
        fetch_status=FetchStatus.OK,
        needs_js=False,
        retry_after_seconds=None,
        html="<p>SEGREDO-HTML</p>",
    )
    assert "SEGREDO-HTML" not in repr(home)


def test_identity_page_url_sem_query_nem_fragmento() -> None:
    page = IdentityPage(kind=PageKind.HOME, url="https://x.example/", text=PageText("", "", (), ""))
    assert "?" not in page.url
    assert "#" not in page.url


# --- read_secondary ----------------------------------------------------------


async def _home_with_links(fetcher: FakePageFetcher) -> HomeRead:
    fetcher.add_html("https://x.example/", HOME_HTML, final_url="https://x.example/")
    fetcher.add_html("https://x.example/contato", _html("Contato"))
    fetcher.add_html("https://x.example/sobre-nos", _html("Sobre"))
    fetcher.add_html("https://x.example/politica-de-privacidade", _html("Privacidade"))
    return await read_home(fetcher, "x.example", allow_http_retry=False)


async def test_read_secondary_devolve_tres_paginas_na_ordem() -> None:
    fetcher = FakePageFetcher()
    home = await _home_with_links(fetcher)
    pages = await read_secondary(fetcher, home, max_pages=4, stop=lambda _t: False)
    assert [p.kind for p in pages] == [PageKind.CONTACT, PageKind.ABOUT, PageKind.PRIVACY]


async def test_read_secondary_nunca_passa_de_max_pages_menos_a_home() -> None:
    fetcher = FakePageFetcher()
    home = await _home_with_links(fetcher)
    await read_secondary(fetcher, home, max_pages=2, stop=lambda _t: False)
    assert len(fetcher.calls) <= 2 + 1  # home + 2 (contato e sobre)


async def test_max_pages_1_so_a_home() -> None:
    fetcher = FakePageFetcher()
    home = await _home_with_links(fetcher)
    pages = await read_secondary(fetcher, home, max_pages=1, stop=lambda _t: False)
    assert pages == ()
    assert fetcher.calls == ["https://x.example/"]


async def test_stop_na_pagina_de_contato_nao_pede_as_outras() -> None:
    fetcher = FakePageFetcher()
    home = await _home_with_links(fetcher)
    pages = await read_secondary(
        fetcher,
        home,
        max_pages=4,
        stop=lambda text: text.title == "Contato",
    )
    assert [p.kind for p in pages] == [PageKind.CONTACT]
    assert "https://x.example/sobre-nos" not in fetcher.calls
    assert "https://x.example/politica-de-privacidade" not in fetcher.calls


async def test_pagina_secundaria_com_falha_e_so_pulada() -> None:
    fetcher = FakePageFetcher()
    home = await _home_with_links(fetcher)
    fetcher.add_status("https://x.example/contato", FetchStatus.HTTP_ERROR, http_status=500)
    pages = await read_secondary(fetcher, home, max_pages=4, stop=lambda _t: False)
    assert [p.kind for p in pages] == [PageKind.ABOUT, PageKind.PRIVACY]
