"""Limpeza de texto e UF da importação (spec 01 §8 test_text.py; R6)."""

from __future__ import annotations

import pytest

from app.services.ingestion.text import clean_text, normalize_uf

UFS_27 = [
    "AC",
    "AL",
    "AP",
    "AM",
    "BA",
    "CE",
    "DF",
    "ES",
    "GO",
    "MA",
    "MT",
    "MS",
    "MG",
    "PA",
    "PB",
    "PR",
    "PE",
    "PI",
    "RJ",
    "RN",
    "RS",
    "RO",
    "RR",
    "SC",
    "SP",
    "SE",
    "TO",
]


def test_clean_text_collapses_whitespace_and_drops_control_chars() -> None:
    assert clean_text("  Exemplo \t Um\nLtda ") == ("Exemplo Um Ltda", False)


@pytest.mark.parametrize("raw", [None, "", "   ", " \t\n "])
def test_clean_text_blank_or_missing_becomes_none(raw: str | None) -> None:
    assert clean_text(raw) == (None, False)


def test_clean_text_truncates_to_255_and_reports_it() -> None:
    value, truncated = clean_text("a" * 300)

    assert value == "a" * 255
    assert truncated is True


def test_clean_text_does_not_truncate_at_the_limit() -> None:
    assert clean_text("b" * 255) == ("b" * 255, False)


def test_clean_text_applies_nfc() -> None:
    value, truncated = clean_text("Cafe\u0301")

    assert value == "Caf\u00e9"
    assert truncated is False


def test_clean_text_strips_trailing_separator_on_the_right() -> None:
    assert clean_text("MARIA EXEMPLO -") == ("MARIA EXEMPLO", False)


def test_clean_text_strips_separators_on_both_ends() -> None:
    assert clean_text("- / EXEMPLO ,:") == ("EXEMPLO", False)


@pytest.mark.parametrize("raw", [" - / ", "-", "/,:", " : , "])
def test_clean_text_only_separators_becomes_none(raw: str) -> None:
    assert clean_text(raw) == (None, False)


def test_clean_text_preserves_case() -> None:
    assert clean_text("eXemplo") == ("eXemplo", False)


@pytest.mark.parametrize("raw", ["=Exemplo", "'Aspas"])
def test_clean_text_keeps_equals_and_apostrophe_untouched(raw: str) -> None:
    assert clean_text(raw) == (raw, False)


def test_clean_text_keeps_inner_separators() -> None:
    assert clean_text("Ana - Exemplo / Filial") == ("Ana - Exemplo / Filial", False)


@pytest.mark.parametrize("raw", ["rj", " RJ ", "Rj"])
def test_normalize_uf_strips_and_uppercases(raw: str) -> None:
    assert normalize_uf(raw) == "RJ"


@pytest.mark.parametrize("raw", ["XX", "R", "RJJ", "", None])
def test_normalize_uf_invalid_or_missing_becomes_none(raw: str | None) -> None:
    assert normalize_uf(raw) is None


@pytest.mark.parametrize("sigla", UFS_27)
def test_normalize_uf_keeps_each_of_the_27_codes(sigla: str) -> None:
    assert normalize_uf(sigla) == sigla


@pytest.mark.parametrize("invisivel", ["\u202e", "\u200b", "\ufeff", "\u2060", "\u00ad"])
def test_clean_text_removes_format_characters_without_leaving_a_space(invisivel: str) -> None:
    assert clean_text(f"1234567890{invisivel}1") == ("12345678901", False)
    assert clean_text(f"Ac{invisivel}me") == ("Acme", False)
