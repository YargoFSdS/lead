"""CPF em texto com separadores variados (pedido t1-002, spec 01 R5)."""

from __future__ import annotations

import time

import pytest

from app.core.normalize import contains_cpf, strip_cpf

_REMOVIDOS = [
    ("JOAO DA SILVA CPF12345678901", "JOAO DA SILVA"),
    ("JOAO 123 456 789 01", "JOAO"),
    ("JOAO 123\u00a0456\u00a0789\u00a001", "JOAO"),
    ("JOAO 123456789-01", "JOAO"),
    ("JOAO 123.456.789/01", "JOAO"),
    ("JOAO 123.456.789.01", "JOAO"),
    ("JOAO 123.456.789\u201301", "JOAO"),
    ("JOAO SILVA12345678901", "JOAO SILVA"),
    ("JOAO 12345678901ME", "JOAO ME"),
    ("CPF12345678901", ""),
    ("JOAO CPF: 123 456 789 01", "JOAO"),
    ("JOAO CPF:12345678901", "JOAO"),
]


@pytest.mark.parametrize(("raw", "expected"), _REMOVIDOS)
def test_strip_cpf_removes_separator_variants(raw: str, expected: str) -> None:
    assert strip_cpf(raw) == expected


@pytest.mark.parametrize("raw", [r for r, _ in _REMOVIDOS])
def test_contains_cpf_detects_separator_variants(raw: str) -> None:
    assert contains_cpf(raw) is True


_INTACTOS = [
    "EXEMPLO 12.345.678/0001-90 LTDA",
    "EXEMPLO 12345678000190 LTDA",
    "EXEMPLO S/A 11222333000181",
    "JOAO (48) 99999-0003",
    "JOAO 1234567890",
    "JOAO 123456789012",
    "JOAO 123 456 789 0",
    "CPF CONSULTORIA LTDA",
]


@pytest.mark.parametrize("raw", _INTACTOS)
def test_not_cpf_untouched(raw: str) -> None:
    assert strip_cpf(raw) == raw
    assert contains_cpf(raw) is False


def test_strip_cpf_adversarial_input_is_fast() -> None:
    raw = "1-1 " * 25_000 + "123 " * 25_000 + "1" * 100_000  # ~200 KB
    t0 = time.perf_counter()
    strip_cpf(raw)
    contains_cpf(raw)
    assert time.perf_counter() - t0 < 0.5


@pytest.mark.parametrize(
    "texto",
    ["JOAO SILVA12345678901", "JOAO 12345678901ME", "CPF12345678901"],
)
def test_mask_text_mascara_cpf_colado_em_letra(texto: str) -> None:
    from app.core.logging import mask_text

    assert "12345678901" not in mask_text(texto)
