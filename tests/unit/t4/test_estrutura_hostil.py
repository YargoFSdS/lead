"""R29: estrutura hostil que enganava a pré-varredura (terceira rodada de segurança)."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from app.domain.enums import PageKind
from app.providers.http.html_structure import (
    MAX_DEPTH,
    MAX_FORMATTING_BUDGET,
    MAX_NODES,
    HtmlTooLarge,
    is_oversized,
    parse_html,
    tree_exceeds_limits,
)
from app.providers.http.needs_js import page_needs_js
from app.services.contact_extraction import extract_contacts
from app.services.crawling.links import select_relevant_links

CAPTURED = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
LIMITE = 2.0
FUNDO = MAX_DEPTH + 50
EMAIL = "a@b.example.org"


def _extrai(html: str):  # type: ignore[no-untyped-def]
    return extract_contacts(
        html,
        page_url="https://empresa.com.br/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.com.br",
        captured_at=CAPTURED,
    )


def _links(html: str):  # type: ignore[no-untyped-def]
    return select_relevant_links(
        html,
        base_url="https://empresa.com.br/",
        site_fqdn="empresa.com.br",
        kinds=list(PageKind),
    )


# Cada caso aninha mais que o teto (profundidade real no parser) escondendo o aninhamento da
# varredura antiga; agora a estimativa conta tudo e recusa.
HOSTIS: dict[str, Callable[[], str]] = {
    "comentario-bang": lambda: "<body><!--x--!>" + "<div>" * FUNDO + EMAIL,
    "comentario-vazio": lambda: "<body><!-->" + "<div>" * FUNDO + EMAIL,
    "script-em-atributo": lambda: '<body><a title="<script>">x</a>' + "<div>" * FUNDO + EMAIL,
    "script-em-textarea": lambda: "<body><textarea><script></textarea>" + "<div>" * FUNDO + EMAIL,
    "style-em-svg": lambda: "<body><svg><style></svg>" + "<div>" * FUNDO + EMAIL,
    "div-barra": lambda: "<body>" + "<div/>" * FUNDO + EMAIL,
    "fechamento-orfao": lambda: "<body>" + "<div></x>" * FUNDO + EMAIL,
    "div-barra-em-svg": lambda: "<body><svg>" + "<div/>" * FUNDO + EMAIL,
}


@pytest.mark.parametrize("nome", HOSTIS)
def test_prefixo_nao_esconde_aninhamento(nome: str) -> None:
    html = HOSTIS[nome]()

    assert is_oversized(html)
    inicio = time.perf_counter()
    assert _extrai(html).counters["skipped_oversized"] == 1
    assert _links(html) == ()
    assert page_needs_js(html) is False
    assert time.perf_counter() - inicio < LIMITE


def test_fechamento_p_e_br_orfaos_contam_como_tag() -> None:
    html = "<body>" + "</p>" * 90_000 + EMAIL

    assert is_oversized(html)
    assert _extrai(html).counters["skipped_oversized"] == 1


def test_fechamento_p_orfao_abaixo_do_teto_termina_rapido() -> None:
    inicio = time.perf_counter()
    resultado = _extrai("<body>" + "</p>" * 30_000 + EMAIL)

    assert time.perf_counter() - inicio < LIMITE
    assert len(resultado.contacts) == 1


def test_formatacao_reconstruida_e_recusada_antes_do_parse() -> None:
    html = "<body><p>" + "".join(f"<b id={i}>" for i in range(250)) + "<p>x" * 19_700

    assert len(html) < 100_000
    assert is_oversized(html)
    assert _extrai(html).counters["skipped_oversized"] == 1


def test_formatacao_fechada_nao_gasta_orcamento() -> None:
    html = "<body>" + "<b>x</b><p>y" * 20_000 + EMAIL

    assert not is_oversized(html)


def test_orcamento_de_formatacao_e_constante_documentada() -> None:
    assert MAX_FORMATTING_BUDGET >= 100_000


def test_arvore_real_acima_do_teto_de_nos_e_recusada_depois_do_parse() -> None:
    # 20 <b> (ids distintos: a cláusula Noah's Ark não os funde) abertos x 12.000 <p>: a
    # estimativa passa (240.000 <= orçamento), o parser cria ~250 mil nós por reconstrução e a
    # medição pós-parse recusa.
    html = "<body><p>" + "".join(f"<b id={i}>" for i in range(20)) + "<p>x" * 12_000
    assert not is_oversized(html)

    with pytest.raises(HtmlTooLarge):
        parse_html(html)
    assert _extrai(html).counters["skipped_oversized"] == 1
    assert _links(html) == ()
    assert page_needs_js(html) is False


def test_tree_exceeds_limits_mede_nos_e_profundidade() -> None:
    from selectolax.lexbor import LexborHTMLParser

    assert not tree_exceeds_limits(LexborHTMLParser("<body><p>oi</p></body>"))
    assert tree_exceeds_limits(LexborHTMLParser("<body>" + "<i></i>" * (MAX_NODES + 1)))
    assert tree_exceeds_limits(LexborHTMLParser("<body>" + "<div>" * 1100))


def test_lt_depois_de_atributo_longo_sem_gt_e_linear() -> None:
    html = "\U0001f600" + "<a " * 19_999 + "x" * 1_900_000 + "/>"
    inicio = time.perf_counter()
    is_oversized(html)

    assert time.perf_counter() - inicio < 1.0


def test_diretorio_de_2600_filiais_e_extraido() -> None:
    linhas = "".join(
        f"<tr><td>Filial {i}</td><td>Rua {i}</td><td><a href='mailto:f{i}@empresa.com.br'>"
        f"f{i}@empresa.com.br</a></td><td>(11) 3{i:03d}-0000</td>"
        "<td><span class=x><i class=icon></i></span></td></tr>"
        for i in range(2600)
    )
    html = f"<html><body><table>{linhas}</table></body></html>"

    assert not is_oversized(html)
    resultado = _extrai(html)
    assert resultado.counters["skipped_oversized"] == 0
    assert len(resultado.contacts) > 0


def test_site_antigo_com_formatacao_sem_fechar_passa() -> None:
    html = "<body>" + "<table><tr><td><font size=2><center><b>Produto<br>" * 90
    html += "contato@empresa.com.br"

    assert not is_oversized(html)
    assert len(_extrai(html).contacts) == 1


def test_marquee_e_ancoras_aninhadas_terminam_rapido() -> None:
    html = "<body>" + '<a href="/contato"><marquee>' * 400 + "<p>y" * 3000
    inicio = time.perf_counter()
    _links(html)
    _extrai(html)

    assert time.perf_counter() - inicio < LIMITE


def test_ancoras_cloudflare_aninhadas_terminam_rapido() -> None:
    html = "<body>" + '<a href="/cdn-cgi/l/email-protection"><marquee>' * 400 + "<p>y" * 3000
    inicio = time.perf_counter()
    _extrai(html)

    assert time.perf_counter() - inicio < LIMITE


def test_muitos_links_em_arvore_funda_nao_e_quadratico() -> None:
    html = "<body>" + "<div>" * 900 + '<a href="/contato">contato</a>' * 500
    inicio = time.perf_counter()
    links = _links(html)

    assert time.perf_counter() - inicio < LIMITE
    assert [link.kind for link in links] == [PageKind.CONTACT]
