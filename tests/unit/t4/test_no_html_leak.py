"""Nenhum HTML sai do extrator (spec 04 R28; §8 `test_no_html_leak.py`, parte da extração)."""

from __future__ import annotations

import dataclasses
import json
import logging
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import BaseModel

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.enums import PageKind, Step
from app.domain.models import JobOptions, StepContext
from app.providers.http.body import decode_body
from app.services.contact_extraction import ExtractionResult, extract_contacts
from app.services.crawling import handler
from app.services.crawling.crawler import CrawledPage
from app.services.crawling.handler import ContactsStepHandler
from tests.unit.t4._handler_fakes import (
    FakeClassifier,
    FakeCrawler,
    FakeSuppression,
    Recorder,
    make_contacts_repo,
    make_deps,
    make_domains_repo,
    make_evidence_repo,
    make_queries,
    result,
    target,
)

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


def test_campos_string_do_contato_ficam_em_320_mesmo_com_json_ld_gigante() -> None:
    bloco = json.dumps(
        {"@type": "T" * 100_000, "contactType": "C" * 100_000, "email": "vendas@empresa.example"}
    )
    resultado = _extrai(f'<script type="application/ld+json">{bloco}</script>')

    assert resultado.contacts
    for item in resultado.contacts:
        for campo in (item.contact, item):
            for texto in _textos(campo):
                assert len(texto) <= 320


def test_decode_body_de_bytes_invalidos_equivale_a_utf8_replace() -> None:
    dados = (FIXTURES / "malicioso" / "bytes_invalidos.html").read_bytes()

    assert decode_body(dados, "text/html") == dados.decode("utf-8", errors="replace")


async def test_sentinela_nao_sai_da_etapa_nem_dos_repositorios_nem_dos_logs(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    clock: FrozenClock,
    settings: Settings,
) -> None:
    """R12, R28: o HTML (com a sentinela) passa pelo extrator real e não sobra em lugar nenhum."""
    rec = Recorder()
    alvo = target("empresa.example")
    evidencias = make_evidence_repo(rec)
    contatos = make_contacts_repo(rec)
    monkeypatch.setattr(handler, "queries", make_queries(rec, (alvo,)))
    monkeypatch.setattr(handler, "domains_repo", make_domains_repo(rec))
    monkeypatch.setattr(handler, "evidence_repo", evidencias)
    monkeypatch.setattr(handler, "contacts_repo", contatos)
    paginas = tuple(
        CrawledPage(
            url="https://empresa.example/" + arq.stem,
            kind=PageKind.HOME,
            html=arq.read_bytes().decode("utf-8", errors="replace"),
            fetched_at=CAPTURED,
        )
        for arq in sorted((FIXTURES / "sites" / "site_normal").glob("*.html"))
    )
    assert any(SENTINELA in p.html for p in paginas)
    deps = make_deps(
        rec,
        clock,
        settings,
        suppression=FakeSuppression(rec),
        classifier=FakeClassifier(rec),
    )
    h = ContactsStepHandler(deps)
    h._crawler = FakeCrawler(rec, {"empresa.example": result(pages=paginas)})  # type: ignore[assignment]
    ctx = StepContext(
        job_id=uuid4(),
        job_item_id=uuid4(),
        company_id=uuid4(),
        step=Step.CONTACTS,
        options=JobOptions(),
        attempt=1,
    )

    with caplog.at_level(logging.DEBUG):
        resultado = await h.handle(ctx)

    assert contatos.calls, "a fixture deve gerar contatos"
    assert not any(SENTINELA in t for t in _textos(resultado))
    recebidos = [d for d, _ in evidencias.calls] + [d for d, _, _ in contatos.calls]
    assert not any(SENTINELA in t for d in recebidos for t in _textos(d))
    assert not any(SENTINELA in t for e in rec.events for t in _textos(e))
    for registro in caplog.records:
        assert SENTINELA not in json.dumps(registro.__dict__, default=str)
