"""Páginas hostis grandes não podem travar a extração (spec 04 R29)."""

from __future__ import annotations

import time
from datetime import UTC, datetime

from app.domain.enums import PageKind
from app.services.contact_extraction import extract_contacts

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
