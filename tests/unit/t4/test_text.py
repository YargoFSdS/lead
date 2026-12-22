"""R26, R27: texto visível, ocultação e blocos de texto."""

from __future__ import annotations

import pytest

from app.services.contact_extraction.text import (
    block_text,
    collapse,
    is_hidden,
    parse,
    prune_hidden,
    visible_text,
)

SECRET = "SEGREDO"


@pytest.mark.parametrize(
    "tag",
    ["script", "style", "noscript", "template", "svg", "iframe", "object", "select", "textarea"],
)
def test_tag_removida_nao_vira_texto(tag: str) -> None:
    html = f"<html><body><p>antes</p><{tag}>{SECRET}</{tag}><p>depois</p></body></html>"

    assert visible_text(html) == "antes depois"


def test_head_removido_nao_vira_texto() -> None:
    html = f"<html><head><title>{SECRET}</title></head><body><p>corpo</p></body></html>"

    assert visible_text(html) == "corpo"


def test_embed_void_nao_quebra_e_nao_vira_texto() -> None:
    html = '<html><body><p>antes</p><embed src="https://x.example/a"><p>depois</p></body></html>'

    assert visible_text(html) == "antes depois"


def test_comentario_removido() -> None:
    html = f"<html><body><p>antes</p><!-- {SECRET} --><p>depois</p></body></html>"

    assert visible_text(html) == "antes depois"


@pytest.mark.parametrize(
    "atributos",
    [
        "hidden",
        'aria-hidden="true"',
        'aria-hidden="TRUE"',
        'type="hidden"',
        'type=" HIDDEN "',
        'style="display:none"',
        'style="DISPLAY : NONE"',
        'style=" display :  none !important "',
        'style="visibility:hidden"',
        'style="Visibility : Hidden"',
        'style="font-size:0"',
        'style="FONT-SIZE : 0"',
        'style="opacity:0"',
        'style="OPACITY : 0"',
    ],
)
def test_marca_de_ocultacao_remove_elemento(atributos: str) -> None:
    html = f"<html><body><p>antes</p><div {atributos}>{SECRET}</div><p>depois</p></body></html>"

    assert visible_text(html) == "antes depois"


@pytest.mark.parametrize(
    "atributos",
    ['aria-hidden="false"', 'style="display:block"', 'style="opacity:1"', 'type="text"'],
)
def test_marca_que_nao_oculta(atributos: str) -> None:
    html = f"<html><body><p>antes</p><div {atributos}>visivel</div></body></html>"

    assert visible_text(html) == "antes visivel"


def test_descendente_de_elemento_oculto_tambem_e_oculto() -> None:
    tree = parse(f'<html><body><div hidden><p><span id="s">{SECRET}</span></p></div></body></html>')
    span = tree.css_first("#s")

    assert span is not None
    assert is_hidden(span) is True
    assert visible_text(tree.html or "") == ""


def test_elemento_visivel_nao_e_oculto() -> None:
    tree = parse('<html><body><p id="p">texto</p></body></html>')
    p = tree.css_first("#p")

    assert p is not None
    assert is_hidden(p) is False


def test_prune_hidden_remove_do_html() -> None:
    tree = parse(
        f"<html><head><title>{SECRET}</title></head><body>"
        f"<!-- {SECRET} --><script>{SECRET}</script>"
        f'<div style="display:none">{SECRET}</div><p>ok</p></body></html>'
    )

    prune_hidden(tree)

    assert SECRET not in (tree.html or "")
    assert tree.css_first("script") is None
    assert tree.css_first("p") is not None


def test_atributos_nao_viram_texto() -> None:
    html = (
        "<html><body>"
        f'<img alt="{SECRET}" title="{SECRET}">'
        f'<input value="{SECRET}" placeholder="{SECRET}">'
        f'<div data-x="{SECRET}" content="{SECRET}">visivel</div>'
        "</body></html>"
    )

    assert visible_text(html) == "visivel"


def test_espacos_sao_colapsados() -> None:
    assert collapse("  a \n\t b  ") == "a b"
    assert visible_text("<html><body><p>a \n\n   b</p>   <p>c</p></body></html>") == "a b c"


def test_visible_text_de_string_vazia() -> None:
    assert visible_text("") == ""


def test_html_sem_body_nao_levanta() -> None:
    assert visible_text("<html><head><title>t</title></head></html>") == ""


def test_body_oculto_resulta_em_vazio() -> None:
    assert visible_text(f"<html><body hidden><p>{SECRET}</p></body></html>") == ""


def test_parse_devolve_arvore_e_nao_levanta() -> None:
    tree = parse("<p>x</p>")

    assert tree.css_first("p") is not None
    assert parse("\x00<<<>>>") is not None


def test_block_text_de_link_em_item_de_lista_e_o_do_li() -> None:
    tree = parse(
        '<html><body><ul><li>Veja <a id="a" href="x">vendas@empresa.example</a> aqui</li>'
        "</ul></body></html>"
    )
    a = tree.css_first("#a")

    assert a is not None
    assert block_text(a) == "Veja vendas@empresa.example aqui"


def test_block_text_sem_ancestral_da_lista_e_o_do_body() -> None:
    tree = parse('<html><body><span>Um</span><a id="a">dois</a></body></html>')
    a = tree.css_first("#a")

    assert a is not None
    assert block_text(a) == "Um dois"


def test_block_text_ignora_descendente_oculto() -> None:
    tree = parse(f'<html><body><li id="li">vis <span hidden>{SECRET}</span> fim</li></body></html>')
    li = tree.css_first("#li")

    assert li is not None
    assert block_text(li) == "vis fim"


@pytest.mark.parametrize(
    "estilo",
    [
        "font-size:0",
        "font-size:0px",
        "font-size:0em",
        "font-size:0rem",
        "font-size:0%",
        "font-size:0pt",
        "font-size:0cm",
        "font-size:0vw",
        "font-size:0vh",
        "font-size:0ex",
        "font-size:0ch",
        "font-size:0mm",
        "font-size:0in",
        "font-size:0pc",
        "font-size:.0px",
        "font-size:0.0pt",
        "font-size:0.0",
        "font-size:00",
        "font-size:0;",
        "font-size:0 !important",
        "opacity:0",
        "opacity:0.0",
        "opacity:0;",
        "opacity:0 !important",
        "OPACITY : 0 ! important",
    ],
)
def test_zero_em_font_size_e_opacity_ocultam(estilo: str) -> None:
    html = (
        f'<html><body><p>antes</p><div style="{estilo}">{SECRET}</div><p>depois</p></body></html>'
    )

    assert visible_text(html) == "antes depois"


@pytest.mark.parametrize(
    "estilo",
    [
        "font-size:0.8em",
        "font-size:0.5rem",
        "font-size:0.5",
        "font-size:10px",
        "opacity:0.5",
        "opacity:0.9",
        "opacity:0.05",
        "opacity: 0.5 !important",
    ],
)
def test_font_size_e_opacity_nao_zero_continuam_visiveis(estilo: str) -> None:
    html = f'<html><body><p>antes</p><div style="{estilo}">visivel</div><p>depois</p></body></html>'

    assert visible_text(html) == "antes visivel depois"
