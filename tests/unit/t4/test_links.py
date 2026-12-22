"""R15, R16: seleção de links relevantes (puro, sem rede)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.enums import PageKind
from app.services.crawling.links import SelectedLink, select_relevant_links

FQDN = "empresa.example"
BASE = f"https://{FQDN}/"
ALL = (PageKind.CONTACT, PageKind.SUPPORT, PageKind.ABOUT, PageKind.CAREERS, PageKind.PRIVACY)
# Limite de R15 (MAX_LINKS_CONSIDERED); literal aqui para o teste não depender de import.
MAX_LINKS_CONSIDERED = 500
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "t4"

# Tabela de palavras-chave de R15 (spec 04, §6.2).
KEYWORDS: dict[PageKind, tuple[str, ...]] = {
    PageKind.CONTACT: (
        "contato",
        "contatos",
        "fale conosco",
        "faleconosco",
        "entre em contato",
        "onde estamos",
        "contact",
        "contact us",
        "contactus",
    ),
    PageKind.SUPPORT: (
        "atendimento",
        "central de atendimento",
        "sac",
        "suporte",
        "ajuda",
        "ouvidoria",
        "support",
        "help",
        "customer service",
    ),
    PageKind.ABOUT: (
        "sobre",
        "sobre nos",
        "quem somos",
        "a empresa",
        "institucional",
        "nossa historia",
        "about",
        "about us",
        "aboutus",
    ),
    PageKind.CAREERS: (
        "trabalhe conosco",
        "trabalheconosco",
        "carreiras",
        "carreira",
        "vagas",
        "faca parte",
        "junte se a nos",
        "careers",
        "jobs",
        "work with us",
    ),
    PageKind.PRIVACY: (
        "politica de privacidade",
        "privacidade",
        "lgpd",
        "privacy",
        "privacy policy",
    ),
}
TABLE = [(kind, kw) for kind, kws in KEYWORDS.items() for kw in kws]


def _page(*anchors: str) -> str:
    return "<html><body>" + "".join(anchors) + "</body></html>"


def _a(href: str, text: str = "Texto neutro", extra: str = "") -> str:
    return f'<a href="{href}"{extra}>{text}</a>'


def _select(
    html: str,
    *,
    kinds: tuple[PageKind, ...] = ALL,
    base: str = BASE,
    fqdn: str = FQDN,
) -> tuple[SelectedLink, ...]:
    return select_relevant_links(html, base_url=base, site_fqdn=fqdn, kinds=kinds)


def _urls(links: tuple[SelectedLink, ...]) -> list[str]:
    return [link.url for link in links]


# ---------------------------------------------------------------------------
# T4-33: palavras-chave e pontuação (R15)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "keyword"), TABLE)
def test_palavra_chave_no_caminho_seleciona_a_categoria(kind: PageKind, keyword: str) -> None:
    slug = keyword.replace(" ", "-")

    links = _select(_page(_a(f"/{slug}")))

    assert links == (SelectedLink(url=f"{BASE}{slug}", kind=kind),)


@pytest.mark.parametrize(("kind", "keyword"), TABLE)
def test_palavra_chave_na_ancora_seleciona_a_categoria(kind: PageKind, keyword: str) -> None:
    links = _select(_page(_a("/pagina", keyword)))

    assert links == (SelectedLink(url=f"{BASE}pagina", kind=kind),)


def test_caminho_com_acentos_e_maiusculas_casa_a_palavra() -> None:
    links = _select(_page(_a("/Fale-Conosco")), kinds=(PageKind.CONTACT,))

    assert _urls(links) == [f"{BASE}Fale-Conosco"]


def test_politica_de_privacidade_com_acento_no_caminho_casa() -> None:
    links = _select(_page(_a("/política-de-privacidade")), kinds=(PageKind.PRIVACY,))

    assert _urls(links) == [f"{BASE}política-de-privacidade"]


def test_ancora_com_maiusculas_e_palavra_composta_casa_suporte() -> None:
    links = _select(_page(_a("/pagina", "Atendimento ao Cliente")), kinds=(PageKind.SUPPORT,))

    assert _urls(links) == [f"{BASE}pagina"]


def test_palavra_inteira_contatos_antigos_casa_contatos() -> None:
    links = _select(_page(_a("/contatos-antigos")), kinds=(PageKind.CONTACT,))

    assert _urls(links) == [f"{BASE}contatos-antigos"]


def test_palavra_no_meio_de_outra_nao_casa() -> None:
    links = _select(_page(_a("/descontato")), kinds=(PageKind.CONTACT,))

    assert links == ()


def test_dois_pontos_no_caminho_vencem_um_na_ancora() -> None:
    # /pagina-a pontua 1 (só âncora); /fale-conosco pontua 2 (caminho). Ordem invertida no HTML.
    html = _page(_a("/pagina-a", "Fale conosco"), _a("/fale-conosco", "Outro"))

    links = _select(html, kinds=(PageKind.CONTACT,))

    assert _urls(links) == [f"{BASE}fale-conosco"]


def test_um_ponto_na_ancora_nao_vence_dois_no_caminho_em_outra_ordem() -> None:
    html = _page(_a("/fale-conosco", "Outro"), _a("/pagina-a", "Fale conosco"))

    links = _select(html, kinds=(PageKind.CONTACT,))

    assert _urls(links) == [f"{BASE}fale-conosco"]


def test_link_que_pontua_em_duas_categorias_empata_e_vai_para_a_primeira_na_ordem() -> None:
    # /contato-privacidade pontua 2 em CONTACT e 2 em PRIVACY: CONTACT vem antes na ordem de visita.
    links = _select(_page(_a("/contato-privacidade")))

    assert links == (SelectedLink(url=f"{BASE}contato-privacidade", kind=PageKind.CONTACT),)


def test_link_com_maior_pontuacao_em_outra_categoria_nao_vira_pagina_desta() -> None:
    # /privacidade pontua 2 em PRIVACY e só 1 em CONTACT (pela âncora): fica com PRIVACY.
    links = _select(_page(_a("/privacidade", "Fale conosco")), kinds=(PageKind.CONTACT,))

    assert links == ()


def test_desempate_pelo_caminho_mais_curto() -> None:
    html = _page(_a("/contatos-x"), _a("/contato"))

    links = _select(html, kinds=(PageKind.CONTACT,))

    assert _urls(links) == [f"{BASE}contato"]


def test_desempate_pela_ordem_alfabetica_da_url() -> None:
    html = _page(_a("/contato-b"), _a("/contato-a"))

    links = _select(html, kinds=(PageKind.CONTACT,))

    assert _urls(links) == [f"{BASE}contato-a"]


def test_privacidade_nao_e_devolvida_quando_kinds_nao_a_pede() -> None:
    links = _select(_page(_a("/privacidade")), kinds=(PageKind.CONTACT, PageKind.SUPPORT))

    assert links == ()


def test_privacidade_e_devolvida_quando_kinds_a_pede() -> None:
    links = _select(_page(_a("/privacidade")), kinds=(PageKind.PRIVACY,))

    assert _urls(links) == [f"{BASE}privacidade"]


def test_resultado_segue_a_ordem_de_visita_das_categorias() -> None:
    html = _page(_a("/sobre-nos"), _a("/contato"))

    links = _select(html, kinds=(PageKind.ABOUT, PageKind.CONTACT))

    assert [link.kind for link in links] == [PageKind.CONTACT, PageKind.ABOUT]


def test_categoria_sem_link_fica_sem_pagina() -> None:
    links = _select(_page(_a("/sobre-nos")), kinds=(PageKind.CONTACT, PageKind.ABOUT))

    assert [link.kind for link in links] == [PageKind.ABOUT]


def test_selecao_e_deterministica_em_cem_chamadas() -> None:
    html = _page(_a("/contato-b"), _a("/contato-a"), _a("/sobre", "Quem somos"), _a("/vagas"))

    primeira = _select(html)
    resultados = {_select(html) for _ in range(100)}

    assert resultados == {primeira}


@pytest.mark.parametrize(
    "html", ["", "<html></html>", "<html><body><p>sem links</p></body></html>"]
)
def test_html_sem_links_devolve_tupla_vazia(html: str) -> None:
    assert _select(html) == ()


# ---------------------------------------------------------------------------
# T4-34: descartes e limite do site (R15, R16)
# ---------------------------------------------------------------------------


def test_url_recusada_por_guard_url_e_descartada() -> None:
    # Porta fora de 80 e 443 é recusada por guard_url, mesmo sendo do próprio site.
    links = _select(_page(_a(f"https://{FQDN}:8443/contato", "Contato")))

    assert links == ()


def test_credenciais_na_url_sao_descartadas() -> None:
    links = _select(_page(_a(f"https://u:s@{FQDN}/contato", "Contato")))

    assert links == ()


def test_link_fora_do_site_e_descartado() -> None:
    links = _select(_page(_a("https://outro.example/contato", "Contato")))

    assert links == ()


def test_a_propria_home_e_descartada() -> None:
    html = _page(_a("/", "Fale conosco"), _a(f"https://{FQDN}/", "Fale conosco"))

    links = _select(html)

    assert links == ()


def test_url_com_300_caracteres_e_aceita() -> None:
    prefixo = f"https://{FQDN}/contato/"
    url = prefixo + "x" * (300 - len(prefixo))

    links = _select(_page(_a(url)), kinds=(PageKind.CONTACT,))

    assert _urls(links) == [url]


def test_url_com_301_caracteres_e_descartada() -> None:
    prefixo = f"https://{FQDN}/contato/"
    url = prefixo + "x" * (301 - len(prefixo))

    links = _select(_page(_a(url)), kinds=(PageKind.CONTACT,))

    assert links == ()


@pytest.mark.parametrize(
    "extensao",
    [
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "zip",
        "rar",
        "jpg",
        "jpeg",
        "png",
        "gif",
        "webp",
        "svg",
        "mp3",
        "mp4",
        "avi",
        "mov",
        "xml",
        "json",
        "css",
        "js",
        "ico",
        "apk",
        "exe",
    ],
)
def test_extensao_que_nao_e_pagina_e_descartada(extensao: str) -> None:
    links = _select(_page(_a(f"/contato.{extensao}")), kinds=(PageKind.CONTACT,))

    assert links == ()


def test_extensao_em_maiusculas_tambem_e_descartada() -> None:
    links = _select(_page(_a("/contato.PDF")), kinds=(PageKind.CONTACT,))

    assert links == ()


@pytest.mark.parametrize(
    "segmento",
    [
        "login",
        "entrar",
        "signin",
        "admin",
        "wp-admin",
        "wp-login.php",
        "carrinho",
        "cart",
        "checkout",
        "minha-conta",
        "account",
        "logout",
        "sair",
        "cdn-cgi",
    ],
)
def test_segmento_proibido_e_descartado(segmento: str) -> None:
    links = _select(_page(_a(f"/{segmento}/contato")), kinds=(PageKind.CONTACT,))

    assert links == ()


def test_segmento_proibido_codificado_em_percentual_e_descartado() -> None:
    links = _select(_page(_a("/log%69n/contato")), kinds=(PageKind.CONTACT,))

    assert links == ()


def test_link_de_protecao_de_email_da_cloudflare_e_descartado() -> None:
    html = _page(_a("/cdn-cgi/l/email-protection", "Contato"))

    links = _select(html, kinds=(PageKind.CONTACT,))

    assert links == ()


def test_rel_nofollow_e_descartado() -> None:
    links = _select(
        _page(_a("/contato", extra=' rel="external nofollow"')), kinds=(PageKind.CONTACT,)
    )

    assert links == ()


def test_ancora_em_elemento_oculto_e_descartada() -> None:
    html = _page('<div hidden><a href="/contato">Contato</a></div>')

    links = _select(html, kinds=(PageKind.CONTACT,))

    assert links == ()


@pytest.mark.parametrize(
    "envoltorio",
    [
        '<div style="display:none"><a href="/contato">Contato</a></div>',
        '<span aria-hidden="true"><a href="/contato">Contato</a></span>',
        '<p style="font-size:0"><a href="/contato">Contato</a></p>',
    ],
)
def test_ancora_oculta_por_estilo_ou_aria_e_descartada(envoltorio: str) -> None:
    links = _select(_page(envoltorio), kinds=(PageKind.CONTACT,))

    assert links == ()


def test_www_com_o_fqdn_e_aceito() -> None:
    links = _select(_page(_a(f"https://www.{FQDN}/contato")), kinds=(PageKind.CONTACT,))

    assert _urls(links) == [f"https://www.{FQDN}/contato"]


def test_subdominio_irmao_e_descartado() -> None:
    links = _select(_page(_a(f"https://blog.{FQDN}/contato")), kinds=(PageKind.CONTACT,))

    assert links == ()


@pytest.mark.parametrize(
    "href",
    ["javascript:void(0)", "mailto:contato@empresa.example", "", "#", "#contato"],
)
def test_href_nao_navegavel_e_descartado(href: str) -> None:
    links = _select(_page(_a(href, "Fale conosco")))

    assert links == ()


def test_relativo_e_resolvido_contra_a_base_url() -> None:
    base = f"https://www.{FQDN}/"

    links = _select(_page(_a("contato", "Fale conosco")), base=base)

    assert _urls(links) == [f"https://www.{FQDN}/contato"]


def test_so_os_primeiros_quinhentos_links_sao_examinados() -> None:
    nao_casam = [_a(f"/pagina-{i}") for i in range(MAX_LINKS_CONSIDERED)]
    html = _page(*nao_casam, _a("/contato"))

    links = _select(html, kinds=(PageKind.CONTACT,))

    assert links == ()


def test_link_quinhentos_e_examinado() -> None:
    nao_casam = [_a(f"/pagina-{i}") for i in range(MAX_LINKS_CONSIDERED - 1)]
    html = _page(*nao_casam, _a("/contato"))

    links = _select(html, kinds=(PageKind.CONTACT,))

    assert _urls(links) == [f"{BASE}contato"]


def test_recurso_embutido_malicioso_nao_gera_link() -> None:
    html = (FIXTURES / "malicioso" / "recursos_embutidos.html").read_text(encoding="utf-8")

    assert _select(html) == ()
