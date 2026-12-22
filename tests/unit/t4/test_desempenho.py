"""Páginas hostis grandes não podem travar a extração (spec 04 R29)."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from app.domain.enums import PageKind
from app.providers.http.html_structure import MAX_DEPTH, MAX_TAGS
from app.providers.http.needs_js import page_needs_js
from app.services.contact_extraction import extract_contacts
from app.services.crawling.links import select_relevant_links

CAPTURED = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _extrai(html: str) -> tuple[int, float]:
    inicio = time.perf_counter()
    resultado = extract_contacts(
        html,
        page_url="https://empresa.example/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.example",
        captured_at=CAPTURED,
    )
    return len(resultado.contacts), time.perf_counter() - inicio


def test_cinco_mil_emails_num_unico_bloco_em_menos_de_2s() -> None:
    texto = " ".join(f"pessoa{i}@dominio{i}.example" for i in range(5000))

    total, tempo = _extrai(f"<div>{texto}</div>")

    assert total > 0
    assert tempo < 2.0


def test_milhares_de_telefones_num_unico_bloco_em_menos_de_2s() -> None:
    texto = " ".join(f"(11) 9{i % 10000:04d}-{(i * 7) % 10000:04d}" for i in range(4000))

    total, tempo = _extrai(f"<div>{texto}</div>")

    assert total > 0
    assert tempo < 2.0


# --- R29: estrutura hostil (quadrática) ---------------------------------------------------

LIMITE = 2.0


def _div_aninhado() -> str:
    return "<body>" + "<div>t " * 3000 + "a@b.example</body>"


def _span_aninhado() -> str:
    return "<body><p>" + "<span>t " * 6000 + "a@b.example</p></body>"


def _links_em_divs() -> str:
    return (
        "<body>"
        + "<div>" * 1500
        + "".join(f"<a href='/c{i}'>" + "<b>x</b>" * 30 + "</a>" for i in range(300))
        + "</body>"
    )


def _ofuscados() -> str:
    return "<body><p>" + " ".join(f"u{i} [at] e{i}.example" for i in range(8000)) + "</p></body>"


def _emails_e_ofuscados() -> str:
    return (
        "<body><p>"
        + " ".join(f"u{i} [at] e{i}.example v{i}@f{i}.example" for i in range(6000))
        + "</p></body>"
    )


def _muitas_tags() -> str:
    return "<body>" + "<div>" * 60000 + "a@b.example</body>"


@pytest.mark.parametrize(
    "html",
    [
        _div_aninhado,
        _span_aninhado,
        _links_em_divs,
        _ofuscados,
        _emails_e_ofuscados,
        _muitas_tags,
    ],
    ids=["div-aninhado", "span-aninhado", "links-em-divs", "ofuscados", "mistos", "muitas-tags"],
)
def test_extract_contacts_estrutura_hostil_em_menos_de_2s(html: Callable[[], str]) -> None:
    _, tempo = _extrai(html())

    assert tempo < LIMITE


@pytest.mark.parametrize("html", [_div_aninhado, _links_em_divs, _muitas_tags])
def test_select_relevant_links_estrutura_hostil_em_menos_de_2s(html: Callable[[], str]) -> None:
    inicio = time.perf_counter()
    select_relevant_links(
        html(),
        base_url="https://empresa.example/",
        site_fqdn="empresa.example",
        kinds=[PageKind.CONTACT],
    )

    assert time.perf_counter() - inicio < LIMITE


@pytest.mark.parametrize("html", [_div_aninhado, _muitas_tags])
def test_page_needs_js_estrutura_hostil_em_menos_de_2s(html: Callable[[], str]) -> None:
    inicio = time.perf_counter()
    page_needs_js(html())

    assert time.perf_counter() - inicio < LIMITE


def test_acima_do_teto_de_estrutura_devolve_vazio_com_contador() -> None:
    html = "<body>" + "<div>" * (MAX_TAGS + 1) + "a@b.example</body>"
    resultado = extract_contacts(
        html,
        page_url="https://empresa.example/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.example",
        captured_at=CAPTURED,
    )

    assert resultado.contacts == ()
    assert resultado.counters["skipped_oversized"] == 1
    assert (
        select_relevant_links(
            html,
            base_url="https://empresa.example/",
            site_fqdn="empresa.example",
            kinds=[PageKind.CONTACT],
        )
        == ()
    )
    assert page_needs_js(html) is False


def test_profundidade_acima_do_teto_tambem_e_ignorada() -> None:
    html = (
        "<body>"
        + "<div>" * (MAX_DEPTH + 1)
        + "a@b.example"
        + "</div>" * (MAX_DEPTH + 1)
        + "</body>"
    )
    resultado = extract_contacts(
        html,
        page_url="https://empresa.example/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.example",
        captured_at=CAPTURED,
    )

    assert resultado.counters["skipped_oversized"] == 1


def test_pagina_normal_nao_conta_skipped_oversized() -> None:
    resultado = extract_contacts(
        "<body><p>a@empresa.example</p></body>",
        page_url="https://empresa.example/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.example",
        captured_at=CAPTURED,
    )

    assert resultado.counters["skipped_oversized"] == 0


def test_paginas_reais_nao_passam_do_teto() -> None:
    from app.providers.http.html_structure import is_oversized

    normal = (
        "<body>" + "<ul>" + "<li>item<br>" * 5000 + "</ul>" + "<svg>" + "<path/>" * 3000 + "</svg>"
    )
    js = "<script>" + "if(a<b){}" * 5000 + "</script><!-- <div><div> -->"

    assert not is_oversized(normal + js + "</body>")
    assert is_oversized("<div>" * (MAX_DEPTH + 1))
    assert is_oversized("<span></span>" * (MAX_TAGS + 1))
