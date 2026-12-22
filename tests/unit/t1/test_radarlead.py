"""Lista do RadarLead: funções puras (spec 01 §8, ADR-0008; R21, R22, R23, R25, R26)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.services.ingestion.radarlead import (
    RADARLEAD_KNOWN_COLUMNS,
    RADARLEAD_USED_COLUMNS,
    classify_lead_state,
    is_plain_phone_cell,
    is_radarlead_header,
    to_generic_row,
    unprotect_cell,
)
from app.services.ingestion.rows import CsvRow

_CABECALHO = Path(__file__).resolve().parents[2] / "fixtures" / "t1" / "radarlead"
_CABECALHO_REAL = _CABECALHO / "cabecalho_real.csv"


def _colunas_do_cabecalho_real() -> list[str]:
    texto = _CABECALHO_REAL.read_text(encoding="utf-8-sig")
    cabecalho = next(csv.reader(texto.splitlines()))
    return [nome.strip().lower() for nome in cabecalho]


# --- R21: reconhecimento pelo cabeçalho ---------------------------------------------------------


def test_real_header_of_34_columns_is_radarlead() -> None:
    assert is_radarlead_header(_colunas_do_cabecalho_real()) is True


def test_only_the_four_signature_columns_is_radarlead() -> None:
    assert is_radarlead_header(["id", "cnpj", "estado", "via/origem"]) is True


def test_header_without_id_is_not_radarlead() -> None:
    assert is_radarlead_header(["cnpj", "estado", "via/origem"]) is False


def test_header_without_estado_is_not_radarlead() -> None:
    assert is_radarlead_header(["id", "cnpj", "via/origem"]) is False


def test_header_without_via_origem_is_not_radarlead() -> None:
    assert is_radarlead_header(["id", "cnpj", "estado"]) is False


def test_generic_header_is_not_radarlead() -> None:
    assert is_radarlead_header(["cnpj", "razao_social", "email"]) is False


def test_known_columns_have_34_items_and_match_the_fixture_header() -> None:
    assert len(RADARLEAD_KNOWN_COLUMNS) == 34
    assert frozenset(_colunas_do_cabecalho_real()) == RADARLEAD_KNOWN_COLUMNS


def test_used_columns_have_11_items_and_are_inside_the_known_ones() -> None:
    assert len(RADARLEAD_USED_COLUMNS) == 11
    assert RADARLEAD_USED_COLUMNS <= RADARLEAD_KNOWN_COLUMNS


# --- R23: apóstrofo de proteção ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("entrada", "saida"),
    [
        (None, None),
        ("'+55 48 99999-0003", "+55 48 99999-0003"),
        ("'=SOMA(A1)", "=SOMA(A1)"),
        ("'-x", "-x"),
        ("'@x", "@x"),
        ("'  =x", "  =x"),
        ("''+55", "'+55"),
        ("'Aspas Barbearia", "'Aspas Barbearia"),
        ("Barbearia", "Barbearia"),
        ("", ""),
        ("'", "'"),
        ("'\t=x", "\t=x"),
        ("'\rx", "\rx"),
    ],
)
def test_unprotect_cell_removes_only_the_protection_apostrophe(
    entrada: str | None, saida: str | None
) -> None:
    assert unprotect_cell(entrada) == saida


# --- R26: estado do lead ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("entrada", "saida"),
    [
        ("confirmado", "confirmed"),
        (" Confirmado ", "confirmed"),
        ("indício", "hint"),
        ("indicio", "hint"),
        ("INDÍCIO", "hint"),
        ("não achado", "not_found"),
        ("nao achado", "not_found"),
        (None, "other"),
        ("", "other"),
        ("Outro Valor", "other"),
    ],
)
def test_classify_lead_state_maps_the_four_states(entrada: str | None, saida: str) -> None:
    assert classify_lead_state(entrada) == saida


# --- R22: mapeamento para as chaves do CSV genérico ---------------------------------------------


def test_to_generic_row_maps_the_radarlead_columns() -> None:
    row = to_generic_row(
        CsvRow(
            line=5,
            cells={
                "cnpj": "11.222.333/0001-81",
                "razão social": "'=Exemplo",
                "nome": "Barbearia",
                "município": "Lages",
                "uf": "sc",
                "site": "x.example",
                "e-mail": "a@b.example",
                "telefone": "1",
                "telefone 2": "2",
                "whatsapp": "'+55 48 99999-0003",
                "estado": "indício",
            },
        )
    )

    assert row.row.line == 5
    assert dict(row.row.cells) == {
        "cnpj": "11.222.333/0001-81",
        "razao_social": "=Exemplo",
        "nome_fantasia": "Barbearia",
        "cidade": "Lages",
        "uf": "sc",
        "website": "x.example",
        "email": "a@b.example",
        "telefone": "1",
    }
    assert row.phone_2 == "2"
    assert row.whatsapp == "+55 48 99999-0003"
    assert row.lead_state == "hint"


def test_to_generic_row_ignores_generic_keys_that_radarlead_does_not_use() -> None:
    row = to_generic_row(CsvRow(line=7, cells={"email": "a@b.example", "website": "x.example"}))

    assert dict(row.row.cells) == {}
    assert row.phone_2 is None
    assert row.whatsapp is None
    assert row.lead_state == "other"


# --- R25: coluna WhatsApp (D1: só para essa coluna) ---------------------------------------------


@pytest.mark.parametrize(
    "texto",
    ["+55 48 99999-0003", "48999990001", "(48) 99999-0001", "48.99999.0001"],
)
def test_is_plain_phone_cell_accepts_digits_spaces_and_phone_marks(texto: str) -> None:
    assert is_plain_phone_cell(texto) is True


@pytest.mark.parametrize(
    "texto",
    ["https://wa.me/5548999990003", "wa.me/55", "ramal 12", ""],
)
def test_is_plain_phone_cell_rejects_links_letters_and_empty(texto: str) -> None:
    assert is_plain_phone_cell(texto) is False
