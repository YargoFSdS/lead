"""Funções puras do runner da importação (spec 01 §5; R17: só o nome, sem controle)."""

from __future__ import annotations

import pytest

from app.services.ingestion.runner import _safe_filename


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("base.csv", "base.csv"),
        ("/a/b/base.csv", "base.csv"),
        ("C:\\Users\\fulano\\leads.csv", "leads.csv"),
        ("dir/", "upload.csv"),
        ("/", "upload.csv"),
        ("", "upload.csv"),
        ("\\", "upload.csv"),
        ("a\u2028b.csv", "ab.csv"),  # separador de linha (Zl)
        ("a\u2029b.csv", "ab.csv"),  # separador de parágrafo (Zp)
        ("x\udcffy.csv", "xy.csv"),  # substituto solto (Cs), inválido em UTF-8
        ("x\u202ey.csv", "xy.csv"),  # controle de direção (Cf)
        ("\u2028/", "upload.csv"),
    ],
)
def test_safe_filename_remove_diretorio_e_caracteres_problematicos(
    bruto: str, esperado: str
) -> None:
    resultado = _safe_filename(bruto)

    assert resultado == esperado
    assert resultado.encode("utf-8") == esperado.encode("utf-8")


def test_safe_filename_so_de_substitutos_cai_no_padrao() -> None:
    assert _safe_filename("\udcff\udcfe") == "upload.csv"
