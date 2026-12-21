"""E-mail (R4) e telefone (R5): normalização pura, sem rede."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.normalize import (
    email_domain,
    is_free_email_domain,
    normalize_email,
    normalize_phone_br,
)

_LIST = Path(__file__).resolve().parents[3] / "config" / "free_email_domains.txt"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Contato@Empresa.Example", "contato@empresa.example"),
        (" Contato@Empresa.Example ", "contato@empresa.example"),
        ("vendas@açúcar.com.br", "vendas@xn--acar-0oa8i.com.br"),
        ("a+tag@empresa.example", "a+tag@empresa.example"),
    ],
)
def test_normalize_email_valid(raw: str, expected: str) -> None:
    assert normalize_email(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["contato@@empresa", "contato", "contato@localhost", "contato [arroba] empresa.example"],
)
def test_normalize_email_invalid(raw: str) -> None:
    assert normalize_email(raw) is None


def test_email_domain() -> None:
    assert email_domain("rh@empresa.com.br") == "empresa.com.br"


def test_free_domain_every_line() -> None:
    lines = [
        ln.strip()
        for ln in _LIST.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("#")
    ]
    assert len(lines) == 40
    assert all(is_free_email_domain(d) for d in lines)


def test_free_domain_by_registrable() -> None:
    assert is_free_email_domain("mail.gmail.com") is True


def test_free_domain_corporate() -> None:
    assert is_free_email_domain("empresa.example") is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("(21) 2222-3333", "+552122223333"),
        ("21 99999-8888", "+5521999998888"),
        ("+55 11 3333-4444", "+551133334444"),
        ("0800 123 4567", "+558001234567"),
    ],
)
def test_normalize_phone_valid(raw: str, expected: str) -> None:
    assert normalize_phone_br(raw) == expected


@pytest.mark.parametrize("raw", ["123", "abc", ""])
def test_normalize_phone_invalid(raw: str) -> None:
    assert normalize_phone_br(raw) is None
