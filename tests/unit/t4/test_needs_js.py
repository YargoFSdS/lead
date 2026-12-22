"""R18: page_needs_js (função pura)."""

from __future__ import annotations

from pathlib import Path

import pytest

import app.providers.http.needs_js as needs_js_module
from app.providers.http.needs_js import NEEDS_JS_MIN_VISIBLE_CHARS, page_needs_js

ROOT_MARKUP = {
    "#root": '<div id="root"></div>',
    "#app": '<div id="app"></div>',
    "#__next": '<div id="__next"></div>',
    "#__nuxt": '<div id="__nuxt"></div>',
    "#q-app": '<div id="q-app"></div>',
    "app-root": "<app-root></app-root>",
    "[ng-app]": "<div ng-app></div>",
    "[data-reactroot]": "<div data-reactroot></div>",
    "[data-server-rendered]": '<div data-server-rendered="true"></div>',
}


def test_limiar_é_200_caracteres_não_brancos() -> None:
    assert NEEDS_JS_MIN_VISIBLE_CHARS == 200


def test_modulo_nao_importa_app_services() -> None:
    fonte = Path(needs_js_module.__file__).read_text(encoding="utf-8")
    assert "app.services" not in fonte


def test_html_vazio_nao_precisa_de_js() -> None:
    assert page_needs_js("") is False


@pytest.mark.parametrize("seletor", list(ROOT_MARKUP))
def test_raiz_de_aplicacao_sem_texto_com_texto_curto_precisa_de_js(seletor: str) -> None:
    html = f"<html><body>{ROOT_MARKUP[seletor]}<p>Olá</p></body></html>"
    assert page_needs_js(html) is True


def test_raiz_de_aplicacao_com_texto_nao_e_sinal() -> None:
    html = '<html><body><div id="root">Olá, bem-vindo</div></body></html>'
    assert page_needs_js(html) is False


def test_noscript_com_javascript_em_maiusculas_com_texto_curto_precisa_de_js() -> None:
    html = "<html><body><noscript>Ative o JavaScript</noscript><p>Oi</p></body></html>"
    assert page_needs_js(html) is True


def test_noscript_sem_javascript_nao_e_sinal() -> None:
    html = "<html><body><noscript>Ative o navegador</noscript><p>Oi</p></body></html>"
    assert page_needs_js(html) is False


def test_tres_scripts_com_texto_curto_precisam_de_js() -> None:
    html = (
        "<html><body><script src='a.js'></script>"
        "<script src='b.js'></script><script src='c.js'></script>"
        "<p>Oi</p></body></html>"
    )
    assert page_needs_js(html) is True


def test_dois_scripts_com_texto_curto_nao_sao_sinal() -> None:
    html = (
        "<html><body><script src='a.js'></script>"
        "<script src='b.js'></script><p>Oi</p></body></html>"
    )
    assert page_needs_js(html) is False


def test_texto_curto_sem_sinal_nao_precisa_de_js() -> None:
    html = "<html><body><p>Empresa de contabilidade em Campinas.</p></body></html>"
    assert page_needs_js(html) is False


def test_texto_longo_com_todos_os_sinais_nao_precisa_de_js() -> None:
    texto = "a" * NEEDS_JS_MIN_VISIBLE_CHARS
    html = (
        '<html><body><div id="root"></div><noscript>JavaScript</noscript>'
        "<script src='a.js'></script><script src='b.js'></script>"
        f"<script src='c.js'></script><p>{texto}</p></body></html>"
    )
    assert page_needs_js(html) is False


def test_199_caracteres_nao_brancos_com_sinal_precisa_de_js() -> None:
    texto = "a" * (NEEDS_JS_MIN_VISIBLE_CHARS - 1)
    html = f'<html><body><div id="root"></div><p>{texto}</p></body></html>'
    assert page_needs_js(html) is True


def test_200_caracteres_nao_brancos_com_sinal_nao_precisa_de_js() -> None:
    texto = "a" * NEEDS_JS_MIN_VISIBLE_CHARS
    html = f'<html><body><div id="root"></div><p>{texto}</p></body></html>'
    assert page_needs_js(html) is False


def test_espacos_nao_contam_para_o_limiar() -> None:
    # 199 caracteres não brancos, mas bem mais de 200 caracteres no total
    texto = " a " * (NEEDS_JS_MIN_VISIBLE_CHARS - 1)
    html = f'<html><body><div id="root"></div><p>{texto}</p></body></html>'
    assert page_needs_js(html) is True


def test_texto_de_script_style_template_svg_nao_conta() -> None:
    longo = "a" * NEEDS_JS_MIN_VISIBLE_CHARS
    html = (
        '<html><body><div id="root"></div>'
        f"<script>{longo}</script><style>{longo}</style>"
        f"<template>{longo}</template><svg><text>{longo}</text></svg>"
        "<p>Oi</p></body></html>"
    )
    assert page_needs_js(html) is True
