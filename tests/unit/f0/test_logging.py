"""Máscara de dados pessoais (R8): `mask` e `mask_text`."""

from __future__ import annotations

import pytest

from app.core.logging import mask, mask_text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("contato@empresa.example", "c***@empresa.example"),
        ("+5521999998888", "+***********88"),
        ("(21) 99999-8888", "(**) *****-**88"),
        ("123.456.789-09", "***.***.***-**"),
        ("@empresa.example", "****@empresa.example"),
        ("sem dados", "sem dados"),
        ("  Contato@EMPRESA.example ", "C***@empresa.example"),
    ],
)
def test_mask(value: str, expected: str) -> None:
    assert mask(value) == expected


@pytest.mark.parametrize(
    "text",
    [
        "11222333000181",
        "11.222.333/0001-81",
        "12ABC34501DE35",
        "12.ABC.345/01DE-35",
        "3f2b8c1e-5521-4999-9888-551199998888",
        "2026-12-21T12:00:00+00:00",
        "0.005000",
        "54321",
    ],
)
def test_mask_text_keeps(text: str) -> None:
    assert mask_text(text) == text


@pytest.mark.parametrize(
    ("text", "forbidden"),
    [
        ("tel 21 2222-3333 ok", "2222-3333"),
        ("tel +55 (21) 2222-3333 ok", "2222-3333"),
        ("tel 0800 123 4567 ok", "123 4567"),
        ("tel +5521999998888 ok", "999998888"),
        ("escreva para contato@empresa.example hoje", "contato@"),
        ("cpf 123.456.789-09 fim", "123.456.789-09"),
        ("cpf 12345678909 fim", "12345678909"),
    ],
)
def test_mask_text_masks(text: str, forbidden: str) -> None:
    out = mask_text(text)
    assert forbidden not in out
    assert out != text


def test_mask_text_email_in_sentence() -> None:
    out = mask_text("falha em contato@empresa.example agora")
    assert out == "falha em c***@empresa.example agora"
