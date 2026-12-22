"""`sanitize_cell` e `join_sanitized` (R18, R20; spec 08 §8)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.services.export.csv_safety import join_sanitized, sanitize_cell

_FIXTURE = Path(__file__).parents[2] / "fixtures" / "t8" / "export" / "celulas_maliciosas.json"
_CASES = json.loads(_FIXTURE.read_text(encoding="utf-8"))
_DANGEROUS = set("=+-@\t\r＝＋－＠")


@pytest.mark.parametrize("case", _CASES, ids=lambda c: repr(c["entrada"]))
def test_tabela_da_spec(case: dict[str, object]) -> None:
    assert sanitize_cell(case["entrada"], e164_phone=bool(case["e164_phone"])) == case["saida"]  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("entrada", "saida"),
    [
        ('=HYPERLINK("http://x.example")', '\'=HYPERLINK("http://x.example")'),
        ("+SOMA(A1:A9)", "'+SOMA(A1:A9)"),
        ("-2+3", "'-2+3"),
        ("@SUM(1)", "'@SUM(1)"),
        ("\t=1+1", "' =1+1"),
        ("\r=1+1", "' =1+1"),
        ("   =1+1", "'   =1+1"),
        ("＝1+1", "'＝1+1"),
        ("Alfa = Beta Ltda", "Alfa = Beta Ltda"),
        ("Alfa-Beta Ltda", "Alfa-Beta Ltda"),
        ('Alfa "Matriz"\n=cmd,Ltda', 'Alfa "Matriz" =cmd,Ltda'),
    ],
)
def test_pares_do_feature(entrada: str, saida: str) -> None:
    assert sanitize_cell(entrada) == saida


def test_controle_c1() -> None:
    assert sanitize_cell("\x85=1") == "'=1"
    assert sanitize_cell("a\u0085b") == "ab"


@given(st.text())
def test_propriedades(texto: str) -> None:
    saida = sanitize_cell(texto)
    assert not any(c in saida for c in "\r\n\t")
    assert saida.lstrip(" ")[:1] not in _DANGEROUS
    assert sanitize_cell(saida) == saida


def test_join_sanitized() -> None:
    assert join_sanitized(["name_match", "=cmd|' /C calc'!A0"]) == "name_match; '=cmd|' /C calc'!A0"
    assert join_sanitized(["=1", "manual_review"]) == "'=1; manual_review"
    assert join_sanitized(["manual_note: a\nb"]) == "manual_note: a b"
    assert join_sanitized([]) == ""
