"""Nenhum HTML sai do extrator (spec 04 R28; §8 `test_no_html_leak.py`, parte da extração)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.domain.enums import PageKind
from app.providers.http.body import decode_body
from app.services.contact_extraction import ExtractionResult, extract_contacts

SENTINELA = "SENTINELA-HTML-NAO-PERSISTIR"
FIXTURES = Path(__file__).parents[2] / "fixtures" / "t4"
CAPTURED = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def _textos(obj: object) -> Iterator[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, BaseModel):
        for nome in type(obj).model_fields:
            yield from _textos(getattr(obj, nome))
    elif dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        for campo in dataclasses.fields(obj):
            yield from _textos(getattr(obj, campo.name))
    elif isinstance(obj, Mapping):
        for chave, valor in obj.items():
            yield from _textos(chave)
            yield from _textos(valor)
    elif isinstance(obj, tuple | list | set | frozenset):
        for item in obj:
            yield from _textos(item)


def _extrai(html: str) -> ExtractionResult:
    return extract_contacts(
        html,
        page_url="https://empresa.example/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.example",
        captured_at=CAPTURED,
    )


@pytest.mark.parametrize("pagina", sorted((FIXTURES / "sites" / "site_normal").glob("*.html")))
def test_sentinela_nao_aparece_no_resultado(pagina: Path) -> None:
    html = pagina.read_bytes().decode("utf-8", errors="replace")
    resultado = _extrai(html)

    assert not any(SENTINELA in texto for texto in _textos(resultado))


def test_sentinela_esta_em_alguma_pagina_do_site_normal() -> None:
    paginas = (FIXTURES / "sites" / "site_normal").glob("*.html")

    assert any(SENTINELA in p.read_text(encoding="utf-8") for p in paginas)


def test_nenhum_campo_do_resultado_tem_marcador_de_tag_nem_passa_de_320() -> None:
    for pagina in (FIXTURES / "sites" / "site_normal").glob("*.html"):
        resultado = _extrai(pagina.read_bytes().decode("utf-8", errors="replace"))
        for texto in _textos(resultado):
            assert len(texto) <= 320
            assert "<a " not in texto
            assert "</" not in texto


def test_decode_body_de_bytes_invalidos_equivale_a_utf8_replace() -> None:
    dados = (FIXTURES / "malicioso" / "bytes_invalidos.html").read_bytes()

    assert decode_body(dados, "text/html") == dados.decode("utf-8", errors="replace")
