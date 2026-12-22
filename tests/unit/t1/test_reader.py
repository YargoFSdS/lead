"""Leitor do CSV: cabeçalho, formato e defeitos (spec 01 §8 test_reader.py; R1, R15, R21, R27)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.ingestion.errors import (
    IMPORT_CSV_PARSE_ERROR,
    IMPORT_DUPLICATE_COLUMN,
    IMPORT_ENCODING_INVALID,
    IMPORT_FILE_EMPTY,
    IMPORT_MISSING_REQUIRED_COLUMN,
    ImportFileError,
)
from app.services.ingestion.reader import (
    GENERIC_COLUMNS,
    REVIEW_COLUMNS,
    CsvSource,
    open_companies_csv,
    open_review_csv,
)

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "t1"
_CABECALHO_REAL = _FIXTURES / "radarlead" / "cabecalho_real.csv"
_BOM = b"\xef\xbb\xbf"


def _arquivo(tmp_path: Path, conteudo: bytes) -> Path:
    caminho = tmp_path / "importacao.csv"
    caminho.write_bytes(conteudo)
    return caminho


def _cabecalho_radarlead(
    *, retirar: tuple[str, ...] = (), acrescentar: tuple[str, ...] = ()
) -> bytes:
    """Cabeçalho real de 34 colunas (BOM, CRLF), com colunas retiradas ou acrescidas, e 1 linha."""
    primeira = _CABECALHO_REAL.read_text(encoding="utf-8-sig").splitlines()[0]
    nomes = [nome for nome in primeira.split(",") if nome not in retirar]
    nomes += list(acrescentar)
    linha = "11222333000181" + "," * (len(nomes) - 1)
    return _BOM + (",".join(nomes) + "\r\n" + linha + "\r\n").encode("utf-8")


# --- R1: delimitador, BOM, CRLF, nomes normalizados ----------------------------------------------


def test_comma_header_is_generic_with_comma_delimiter(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social\n"))

    assert fonte == CsvSource(
        path=fonte.path,
        fmt="generic",
        delimiter=",",
        width=2,
        columns=((0, "cnpj"), (1, "razao_social")),
        unknown_columns=0,
    )


def test_semicolon_header_uses_semicolon_delimiter(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj;razao_social\n"))

    assert fonte.delimiter == ";"
    assert fonte.columns == ((0, "cnpj"), (1, "razao_social"))


def test_header_with_comma_and_semicolon_uses_comma_delimiter(tmp_path: Path) -> None:
    # "cnpj,a;b": tem ";" e tem "," -> delimitador ",". "a;b" é uma coluna desconhecida.
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj,a;b\n"))

    assert fonte.delimiter == ","
    assert fonte.columns == ((0, "cnpj"),)
    assert fonte.unknown_columns == 1


def test_literal_example_cnpj_semicolon_a_comma_b_uses_comma_and_misses_cnpj(
    tmp_path: Path,
) -> None:
    # Exemplo literal da spec: "cnpj;a,b" -> delimitador ",", campos "cnpj;a" e "b": sem "cnpj".
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, b"cnpj;a,b\n"))

    assert erro.value.code == IMPORT_MISSING_REQUIRED_COLUMN


def test_bom_is_removed_before_reading_names(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, _BOM + b"cnpj,razao_social\n"))

    assert fonte.columns == ((0, "cnpj"), (1, "razao_social"))


def test_crlf_line_ending_is_accepted(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social\r\nx\r\n"))

    assert fonte.columns == ((0, "cnpj"), (1, "razao_social"))
    assert fonte.width == 2


def test_names_are_stripped_and_lowercased(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, b" CNPJ , Razao_Social \n"))

    assert fonte.columns == ((0, "cnpj"), (1, "razao_social"))


def test_unknown_column_is_counted_and_not_read(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, b"uf,cnpj,extra\n"))

    assert fonte.columns == ((0, "uf"), (1, "cnpj"))
    assert fonte.unknown_columns == 1


def test_repeated_unknown_columns_are_accepted(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj,extra,extra\n"))

    assert fonte.columns == ((0, "cnpj"),)
    assert fonte.unknown_columns == 2


# --- R15: defeitos de cabeçalho ------------------------------------------------------------------


@pytest.mark.parametrize(
    "conteudo",
    [b"", b"\n", _BOM, b"   \r\n", b"\xef\xbb\xbf\r\n"],
    ids=["zero_bytes", "so_quebra", "so_bom", "so_espacos", "bom_e_quebra"],
)
def test_empty_or_blank_file_is_import_file_empty(tmp_path: Path, conteudo: bytes) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, conteudo))

    assert erro.value.code == IMPORT_FILE_EMPTY


def test_invalid_utf8_header_is_encoding_invalid(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, b"cnpj,raz\xff\xfeo\n"))

    assert erro.value.code == IMPORT_ENCODING_INVALID


def test_invalid_bytes_after_header_do_not_fail_the_header(tmp_path: Path) -> None:
    # R15: o cabeçalho é validado sozinho; bytes ruins no corpo são defeito do meio do arquivo.
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social\n11222333000181,Caf\xe9\n"))

    assert fonte.columns == ((0, "cnpj"), (1, "razao_social"))


def test_header_with_field_over_csv_limit_is_csv_parse_error(tmp_path: Path) -> None:
    conteudo = b"cnpj," + b"x" * 200_000 + b"\n"

    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, conteudo))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR


def test_generic_header_without_cnpj_is_missing_required_column(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, b"razao_social,cidade\n"))

    assert erro.value.code == IMPORT_MISSING_REQUIRED_COLUMN


def test_repeated_recognized_column_is_duplicate(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social,cnpj\n"))

    assert erro.value.code == IMPORT_DUPLICATE_COLUMN


def test_missing_required_is_checked_before_duplicate(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, b"razao_social,razao_social\n"))

    assert erro.value.code == IMPORT_MISSING_REQUIRED_COLUMN


def test_defect_message_is_only_the_code_and_hides_header_marker(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social,cnpj,MARCADOR-CABECALHO\n"))

    assert str(erro.value) == IMPORT_DUPLICATE_COLUMN
    assert "MARCADOR-CABECALHO" not in repr(erro.value)
    assert erro.value.__cause__ is None


# --- Fixtures de spec §9 -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("nome", "colunas", "delimitador"),
    [
        ("empresas_minimo.csv", ((0, "cnpj"),), ","),
        (
            "empresas_completo.csv",
            (
                (0, "cnpj"),
                (1, "razao_social"),
                (2, "nome_fantasia"),
                (3, "cidade"),
                (4, "uf"),
                (5, "website"),
                (6, "email"),
                (7, "telefone"),
            ),
            ",",
        ),
        ("empresas_ponto_virgula.csv", ((0, "cnpj"), (1, "razao_social")), ";"),
        ("empresas_bom.csv", ((0, "cnpj"), (1, "razao_social")), ","),
        ("empresas_latin1.csv", ((0, "cnpj"), (1, "razao_social")), ","),
    ],
)
def test_spec_fixture_headers_are_read(
    nome: str, colunas: tuple[tuple[int, str], ...], delimitador: str
) -> None:
    fonte = open_companies_csv(_FIXTURES / nome)

    assert fonte.fmt == "generic"
    assert fonte.columns == colunas
    assert fonte.delimiter == delimitador


def test_fixture_without_cnpj_is_missing_required_column() -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_FIXTURES / "sem_coluna_cnpj.csv")

    assert erro.value.code == IMPORT_MISSING_REQUIRED_COLUMN


def test_fixture_zero_bytes_is_import_file_empty() -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_FIXTURES / "vazio.csv")

    assert erro.value.code == IMPORT_FILE_EMPTY


# --- Revisão: open_review_csv (R18) --------------------------------------------------------------


def test_review_header_with_two_required_columns_is_review(tmp_path: Path) -> None:
    fonte = open_review_csv(_arquivo(tmp_path, b"company_domain_id,decisao\n"))

    assert fonte.fmt == "review"
    assert fonte.columns == ((0, "company_domain_id"), (1, "decisao"))
    assert fonte.unknown_columns == 0


def test_review_header_without_decisao_is_missing_required_column(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_review_csv(_arquivo(tmp_path, b"company_domain_id,motivo_decisao\n"))

    assert erro.value.code == IMPORT_MISSING_REQUIRED_COLUMN


def test_review_header_without_company_domain_id_is_missing_required_column(
    tmp_path: Path,
) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_review_csv(_arquivo(tmp_path, b"decisao\n"))

    assert erro.value.code == IMPORT_MISSING_REQUIRED_COLUMN


def test_review_header_with_repeated_decisao_is_duplicate(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_review_csv(_arquivo(tmp_path, b"company_domain_id,decisao,decisao\n"))

    assert erro.value.code == IMPORT_DUPLICATE_COLUMN


def test_review_queue_with_19_columns_reads_only_the_three_review_columns() -> None:
    fonte = open_review_csv(_FIXTURES / "revisao_fila_19_colunas.csv")

    assert fonte.fmt == "review"
    assert fonte.width == 19
    assert fonte.columns == ((0, "company_domain_id"), (17, "decisao"), (18, "motivo_decisao"))
    assert fonte.unknown_columns == 16
    assert {name for _, name in fonte.columns} <= REVIEW_COLUMNS


def test_review_minimo_fixture_is_review() -> None:
    fonte = open_review_csv(_FIXTURES / "revisao_minimo.csv")

    assert fonte.fmt == "review"
    assert fonte.columns == ((0, "company_domain_id"), (1, "decisao"), (2, "motivo_decisao"))


def test_generic_columns_constant_has_the_eight_spec_columns() -> None:
    esperadas = frozenset(
        {"cnpj", "razao_social", "nome_fantasia", "cidade", "uf", "website", "email", "telefone"}
    )

    assert esperadas == GENERIC_COLUMNS


# --- R21: lista do RadarLead (cabeçalho) ---------------------------------------------------------


def test_real_radarlead_header_is_radarlead_with_eleven_read_columns(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, _cabecalho_radarlead()))

    assert fonte.fmt == "radarlead"
    assert fonte.width == 34
    assert fonte.columns == (
        (1, "uf"),
        (2, "município"),
        (4, "nome"),
        (7, "estado"),
        (10, "telefone"),
        (12, "telefone 2"),
        (13, "whatsapp"),
        (15, "e-mail"),
        (17, "site"),
        (29, "cnpj"),
        (30, "razão social"),
    )
    assert fonte.unknown_columns == 0


def test_radarlead_header_without_id_is_generic(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, _cabecalho_radarlead(retirar=("id",))))

    assert fonte.fmt == "generic"
    assert fonte.columns == ((0, "uf"), (9, "telefone"), (28, "cnpj"))


def test_radarlead_header_without_estado_is_generic(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, _cabecalho_radarlead(retirar=("Estado",))))

    assert fonte.fmt == "generic"
    assert fonte.columns == ((1, "uf"), (9, "telefone"), (28, "cnpj"))


def test_radarlead_header_without_via_origem_is_generic(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, _cabecalho_radarlead(retirar=("Via/Origem",))))

    assert fonte.fmt == "generic"
    assert fonte.columns == ((1, "uf"), (9, "telefone"), (28, "cnpj"))


def test_radarlead_repeated_email_is_duplicate(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, _cabecalho_radarlead(acrescentar=("E-mail",))))

    assert erro.value.code == IMPORT_DUPLICATE_COLUMN


def test_radarlead_repeated_bairro_is_accepted(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, _cabecalho_radarlead(acrescentar=("Bairro",))))

    assert fonte.fmt == "radarlead"
    assert len(fonte.columns) == 11
    assert fonte.unknown_columns == 0


def test_radarlead_column_outside_the_34_counts_as_unknown(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, _cabecalho_radarlead(acrescentar=("Extra",))))

    assert fonte.fmt == "radarlead"
    assert fonte.unknown_columns == 1


def test_radarlead_header_error_message_hides_cell_content(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(
            _arquivo(tmp_path, _cabecalho_radarlead(acrescentar=("E-mail", "MARCADOR-CABECALHO")))
        )

    assert str(erro.value) == IMPORT_DUPLICATE_COLUMN
    assert "MARCADOR-CABECALHO" not in str(erro.value)
