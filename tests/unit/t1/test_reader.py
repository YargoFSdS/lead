"""Leitor do CSV: cabeçalho, formato e defeitos (spec 01 §8 test_reader.py; R1, R15, R21, R27)."""

from __future__ import annotations

import csv
from collections.abc import Callable
from pathlib import Path

import pytest

from app.services.ingestion import reader as reader_module
from app.services.ingestion.errors import (
    IMPORT_CSV_PARSE_ERROR,
    IMPORT_DUPLICATE_COLUMN,
    IMPORT_ENCODING_INVALID,
    IMPORT_FILE_EMPTY,
    IMPORT_MISSING_REQUIRED_COLUMN,
    ImportFileError,
)
from app.services.ingestion.radarlead import RADARLEAD_USED_COLUMNS
from app.services.ingestion.reader import (
    GENERIC_COLUMNS,
    MAX_HEADER_BYTES,
    REVIEW_COLUMNS,
    CsvSource,
    iter_batches,
    open_companies_csv,
    open_review_csv,
)
from app.services.ingestion.rows import CsvRow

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


# --- cabeçalho sem quebra de linha: leitura limitada ---------------------------------------------


@pytest.mark.parametrize("abrir", [open_companies_csv, open_review_csv])
def test_header_without_line_break_above_the_limit_is_parse_error(
    tmp_path: Path, abrir: Callable[[Path], CsvSource]
) -> None:
    caminho = _arquivo(tmp_path, b"cnpj," + b"x" * (MAX_HEADER_BYTES + 10))

    with pytest.raises(ImportFileError) as erro:
        abrir(caminho)

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR
    assert str(erro.value) == IMPORT_CSV_PARSE_ERROR


def test_header_exactly_at_the_limit_is_accepted(tmp_path: Path) -> None:
    cabecalho = b"cnpj," + b"x" * (MAX_HEADER_BYTES - len(b"cnpj,") - 1)
    fonte = open_companies_csv(_arquivo(tmp_path, cabecalho + b"\n"))

    assert fonte.columns == ((0, "cnpj"),)


# --- iter_batches (R14, R15, R27) --------------------------------------------------------------


def _lotes(tmp_path: Path, conteudo: bytes, *, batch_size: int = 1000) -> list[list[CsvRow]]:
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))
    return list(iter_batches(fonte, batch_size=batch_size))


def test_three_rows_form_one_batch_numbered_from_two(tmp_path: Path) -> None:
    lotes = _lotes(tmp_path, b"cnpj,uf\n1,SC\n2,PR\n3,RS\n")

    assert len(lotes) == 1
    assert [linha.line for linha in lotes[0]] == [2, 3, 4]
    assert [dict(linha.cells) for linha in lotes[0]] == [
        {"cnpj": "1", "uf": "SC"},
        {"cnpj": "2", "uf": "PR"},
        {"cnpj": "3", "uf": "RS"},
    ]


def test_cnpj_with_leading_zero_stays_text(tmp_path: Path) -> None:
    lotes = _lotes(tmp_path, b"cnpj\n00123456000195\n")

    assert lotes[0][0].cells["cnpj"] == "00123456000195"


def test_empty_and_blank_cells_are_absent_and_edge_spaces_are_kept(tmp_path: Path) -> None:
    lotes = _lotes(tmp_path, b"cnpj,uf,cidade\n1,,   \n2, SC ,Rio\n")

    assert dict(lotes[0][0].cells) == {"cnpj": "1"}
    assert dict(lotes[0][1].cells) == {"cnpj": "2", "uf": " SC ", "cidade": "Rio"}


def test_quoted_field_with_delimiter_inside_is_one_value(tmp_path: Path) -> None:
    lotes = _lotes(tmp_path, b'cnpj,razao_social\n1,"Exemplo, Um"\n')

    assert lotes[0][0].cells["razao_social"] == "Exemplo, Um"


def test_short_line_leaves_missing_fields_absent_and_long_line_drops_the_extra(
    tmp_path: Path,
) -> None:
    lotes = _lotes(tmp_path, b"cnpj,uf,cidade\n1,SC\n2,PR,Rio,sobra,mais\n")

    assert dict(lotes[0][0].cells) == {"cnpj": "1", "uf": "SC"}
    assert dict(lotes[0][1].cells) == {"cnpj": "2", "uf": "PR", "cidade": "Rio"}


def test_semicolon_bom_and_crlf_give_the_same_rows(tmp_path: Path) -> None:
    base = _lotes(tmp_path, b"cnpj,uf\n1,SC\n2,PR\n")
    outro = _lotes(tmp_path, _BOM + b"cnpj;uf\r\n1;SC\r\n2;PR\r\n")

    assert outro == base
    assert [linha.line for linha in outro[0]] == [2, 3]


def test_2500_rows_come_in_batches_of_1000_1000_500_with_continuous_numbering(
    tmp_path: Path,
) -> None:
    corpo = b"".join(b"%d,SC\n" % n for n in range(2500))
    lotes = _lotes(tmp_path, b"cnpj,uf\n" + corpo, batch_size=1000)

    assert [len(lote) for lote in lotes] == [1000, 1000, 500]
    assert [linha.line for lote in lotes for linha in lote] == list(range(2, 2502))


def test_header_only_file_has_no_batch(tmp_path: Path) -> None:
    assert _lotes(tmp_path, b"cnpj,uf\n") == []
    assert _lotes(tmp_path, b"cnpj,uf") == []


def test_unread_radarlead_columns_never_reach_the_cells(tmp_path: Path) -> None:
    nomes = _CABECALHO_REAL.read_text(encoding="utf-8-sig").splitlines()[0].split(",")
    valores = ["NAO-LER"] * len(nomes)
    valores[nomes.index("CNPJ")] = "11222333000181"
    valores[nomes.index("UF")] = "SC"
    conteudo = _BOM + (",".join(nomes) + "\r\n" + ",".join(valores) + "\r\n").encode("utf-8")
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))
    lotes = list(iter_batches(fonte))

    celulas = lotes[0][0].cells
    assert set(celulas) <= RADARLEAD_USED_COLUMNS
    assert celulas["cnpj"] == "11222333000181"
    assert celulas["uf"] == "SC"
    # As 11 lidas aparecem; só as duas acima têm valor útil, as outras nove levam NAO-LER.
    assert len(celulas) == 11
    nao_lidas = [n for n in nomes if n.strip().lower() not in RADARLEAD_USED_COLUMNS]
    assert len(nao_lidas) == 23  # 34 colunas menos as 11 lidas
    assert not any(nome.lower() in celulas for nome in nao_lidas)


def test_radarlead_example_sc_has_ten_rows_and_line_eight_keeps_the_comma(tmp_path: Path) -> None:
    fonte = open_companies_csv(_FIXTURES / "radarlead" / "exemplo-SC.csv")
    linhas = [linha for lote in iter_batches(fonte) for linha in lote]

    assert len(linhas) == 10
    assert linhas[6].line == 8
    assert linhas[6].cells["razão social"] == "Exemplo Sete Cabelos, Barba e Cia Ltda"


def test_invalid_utf8_in_the_middle_is_encoding_error_without_leaking(tmp_path: Path) -> None:
    linhas = [b"cnpj,razao_social"] + [b"%d,Nome" % n for n in range(1, 2000)]
    linhas[1500] = b"1500,MARCADOR-LINHA \xff\xfe"
    fonte = open_companies_csv(_arquivo(tmp_path, b"\n".join(linhas) + b"\n"))

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(fonte))

    assert erro.value.code == IMPORT_ENCODING_INVALID
    assert str(erro.value) == IMPORT_ENCODING_INVALID
    assert erro.value.__cause__ is None
    assert "MARCADOR-LINHA" not in repr(erro.value)


def test_unclosed_quote_is_parse_error_or_plain_text(tmp_path: Path) -> None:
    linhas = [b"cnpj,razao_social"] + [b"%d,Nome" % n for n in range(1, 300)]
    linhas[150] = b'150,"aberta MARCADOR-LINHA'
    fonte = open_companies_csv(_arquivo(tmp_path, b"\n".join(linhas) + b"\n"))

    # Se o Polars ler como texto, não se força o erro (plano T1-14); se acusar, o erro é limpo.
    capturado: list[ImportFileError] = []
    lotes: list[list[CsvRow]] = []
    try:
        lotes = list(iter_batches(fonte))
    except ImportFileError as erro:
        capturado.append(erro)
    assert capturado or lotes
    for erro in capturado:
        assert erro.code == IMPORT_CSV_PARSE_ERROR
        assert str(erro) == IMPORT_CSV_PARSE_ERROR
        assert erro.__cause__ is None
        assert "MARCADOR-LINHA" not in repr(erro)


# --- Revisão de segurança: compressão, teto de célula, memória, contexto (R14, R15, R27) --------


def _bomba_zlib() -> bytes:
    """Fluxo zlib cujo conteúdo descomprimido começa por `,cnpj\\n` (prova f.py do revisor)."""
    import struct
    import zlib

    primeira = b",cnpj\n" + b"A" * (49728 - len(b",cnpj\n") - 1) + b"\n"
    linha = b"razao " + b"Z" * 100 + b",11222333000181\n"
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
    corpo = compressor.compress(linha * 1000) + compressor.flush()
    soma = zlib.adler32(linha * 1000, zlib.adler32(primeira))
    return b"\x78\x01\x00\x40\xc2\xbf\x3d" + primeira + corpo + struct.pack(">I", soma)


def _abrir_e_ler(abrir: Callable[[Path], CsvSource], caminho: Path) -> list[list[CsvRow]]:
    return list(iter_batches(abrir(caminho)))


@pytest.mark.parametrize("abrir", [open_companies_csv, open_review_csv])
def test_zlib_stream_with_valid_looking_header_is_refused_with_zero_batches(
    tmp_path: Path, abrir: Callable[[Path], CsvSource]
) -> None:
    caminho = _arquivo(tmp_path, _bomba_zlib())

    with pytest.raises(ImportFileError) as erro:
        _abrir_e_ler(abrir, caminho)

    assert erro.value.code == IMPORT_ENCODING_INVALID


@pytest.mark.parametrize(
    "assinatura",
    [
        b"\x1f\x8b\x08\x00",
        b"\x28\xb5\x2f\xfd",
        b"PK\x03\x04",
    ],
)
def test_compression_signature_after_bom_is_refused(tmp_path: Path, assinatura: bytes) -> None:
    conteudo = _BOM + assinatura + b"cnpj,razao_social\n11222333000181,Nome\n"

    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, conteudo))

    assert erro.value.code == IMPORT_ENCODING_INVALID


def test_control_character_in_header_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, b"cnpj,razao\x01social\n"))

    assert erro.value.code == IMPORT_ENCODING_INVALID


def test_tab_inside_header_is_not_a_refusal(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social\t\r\n"))

    assert fonte.columns == ((0, "cnpj"), (1, "razao_social"))


def test_csv_error_in_header_is_parse_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _quebra(*_args: object, **_kwargs: object) -> object:
        raise csv.Error("conteudo do arquivo")

    monkeypatch.setattr(reader_module.csv, "reader", _quebra)

    with pytest.raises(ImportFileError) as erro:
        open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social\n"))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR
    assert erro.value.__context__ is None


_TETO = 65_536


def test_cell_above_the_cap_is_parse_error_without_leaking(tmp_path: Path) -> None:
    conteudo = b"cnpj,razao_social\n1,ok\n2," + b"M" * (_TETO + 1) + b"\n3,ok\n"
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(fonte))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR
    assert len(repr(erro.value)) < 200
    assert erro.value.__context__ is None
    assert erro.value.__cause__ is None


def test_cell_in_unread_column_above_the_cap_is_also_refused(tmp_path: Path) -> None:
    conteudo = b"cnpj,obs\n1," + b"M" * (_TETO + 1) + b"\n"
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(fonte))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR


def test_physical_line_above_the_cap_without_newline_is_parse_error(tmp_path: Path) -> None:
    conteudo = b"cnpj,razao_social\n1,ok\n" + b"1,a," * (_TETO // 4 + 10)
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(fonte))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR


def test_cell_exactly_at_the_cap_is_accepted(tmp_path: Path) -> None:
    conteudo = b"cnpj,razao_social\n1," + b"M" * (_TETO - 2) + b"\n"
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))

    lotes = list(iter_batches(fonte))

    assert len(lotes[0][0].cells["razao_social"]) == _TETO - 2


def test_unclosed_quote_over_the_cell_limit_is_parse_error_without_context(
    tmp_path: Path,
) -> None:
    corpo = b"".join(b"%d,linha MARCADOR-LINHA\n" % n for n in range(6_000))
    fonte = open_companies_csv(_arquivo(tmp_path, b'cnpj,razao_social\n1,"aberta\n' + corpo))

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(fonte))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR
    assert erro.value.__context__ is None
    assert erro.value.__cause__ is None
    assert "MARCADOR-LINHA" not in repr(erro.value)


def test_invalid_utf8_error_has_no_context(tmp_path: Path) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj,obs\n1,\xff\xfe MARCADOR-LINHA\n"))

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(fonte))

    assert erro.value.code == IMPORT_ENCODING_INVALID
    assert erro.value.__context__ is None
    assert erro.value.__cause__ is None


def test_file_removed_after_header_is_parse_error_without_context(tmp_path: Path) -> None:
    caminho = _arquivo(tmp_path, b"cnpj,razao_social\n1,Nome\n")
    fonte = open_companies_csv(caminho)
    caminho.unlink()

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(fonte))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR
    assert erro.value.__context__ is None


def test_blank_line_is_skipped_and_keeps_physical_numbering(tmp_path: Path) -> None:
    lotes = _lotes(tmp_path, b"cnpj,razao_social\n1,a\n\n\n2,b\n\n")

    assert [(r.line, r.cells) for r in lotes[0]] == [
        (2, {"cnpj": "1", "razao_social": "a"}),
        (5, {"cnpj": "2", "razao_social": "b"}),
    ]


def test_blank_line_is_skipped_in_the_review_csv_too(tmp_path: Path) -> None:
    caminho = _arquivo(tmp_path, b"company_domain_id,decisao\r\n\r\nab,CONFIRMAR\r\n\r\n")

    lotes = list(iter_batches(open_review_csv(caminho)))

    assert [(r.line, r.cells) for r in lotes[0]] == [
        (3, {"company_domain_id": "ab", "decisao": "CONFIRMAR"})
    ]


def test_row_with_only_empty_cells_is_not_skipped(tmp_path: Path) -> None:
    lotes = _lotes(tmp_path, b"cnpj,razao_social\n,\n")

    assert [(r.line, r.cells) for r in lotes[0]] == [(2, {})]


def test_nul_in_a_data_line_is_parse_error_without_leaking(tmp_path: Path) -> None:
    caminho = _arquivo(
        tmp_path, b"company_domain_id,decisao,motivo_decisao\nab\x00c,CONFIRMAR,nota MARCADOR\n"
    )

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(open_review_csv(caminho)))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR
    assert erro.value.__context__ is None
    assert "MARCADOR" not in repr(erro.value)


def test_record_spanning_physical_lines_is_refused_without_reading_unread_columns(
    tmp_path: Path,
) -> None:
    cabecalho = "id,cnpj,razão social,nome,estado,via/origem,endereço completo,qtd sócios,e-mail"
    linhas = [
        '1,11222333000181,"ACME,A,confirmado,x,RUA NAO-LER 10,2,a@acme.example',
        "2,22333444000181,BETA,B,confirmado,x,AV NAO-LER-SOCIO 99,3,b@beta.example",
        "3,33444555000181,GAMA,G,confirmado,x,NAO-LER,1,",
    ]
    conteudo = _BOM + (cabecalho + "\r\n" + "\r\n".join(linhas) + "\r\n").encode()
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))
    lidas: list[CsvRow] = []

    def _consumir() -> None:
        for lote in iter_batches(fonte):
            lidas.extend(lote)

    with pytest.raises(ImportFileError) as erro:
        _consumir()

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR
    assert not any("NAO-LER" in str(r.cells) for r in lidas)


def test_quoted_field_with_line_break_is_refused(tmp_path: Path) -> None:
    caminho = _arquivo(tmp_path, b'cnpj,razao_social\n11222333000181,"ACME\nfilial"\n')

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(open_companies_csv(caminho)))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR


def test_cap_holds_even_if_another_module_raises_the_csv_field_limit(tmp_path: Path) -> None:
    import sys

    conteudo = b"cnpj,razao_social\n1,ok\n2," + b"M" * (_TETO + 1) + b"\n"
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))
    antigo = csv.field_size_limit(sys.maxsize)
    try:
        with pytest.raises(ImportFileError) as erro:
            list(iter_batches(fonte))
    finally:
        csv.field_size_limit(antigo)

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR


def test_batch_closes_by_accumulated_bytes_before_1000_rows(tmp_path: Path) -> None:
    linha = b"11222333000181," + b"N" * 60_000 + b"\n"
    fonte = open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social\n" + linha * 400))

    lotes = list(iter_batches(fonte))

    assert sum(len(lote) for lote in lotes) == 400
    assert len(lotes) >= 3
    assert all(len(lote) * 60_000 < 8 * 1_048_576 + 60_100 for lote in lotes)


def test_normal_batches_still_have_1000_rows(tmp_path: Path) -> None:
    corpo = b"".join(b"%d,Nome\n" % n for n in range(2500))
    lotes = list(
        iter_batches(open_companies_csv(_arquivo(tmp_path, b"cnpj,razao_social\n" + corpo)))
    )

    assert [len(lote) for lote in lotes] == [1000, 1000, 500]


@pytest.mark.parametrize("cabecalho", [b"BZhang,cnpj\n", b"x^2,cnpj\n", b"PK,cnpj\n"])
def test_legitimate_header_that_looks_like_a_signature_is_accepted(
    tmp_path: Path, cabecalho: bytes
) -> None:
    fonte = open_companies_csv(_arquivo(tmp_path, cabecalho))

    assert (1, "cnpj") in fonte.columns


def _rss_anon_mib() -> int:
    for linha in Path("/proc/self/status").read_text().splitlines():
        if linha.startswith("RssAnon"):
            return int(linha.split()[1]) // 1024
    raise AssertionError("RssAnon ausente")


def test_memory_does_not_grow_with_file_size_when_consumer_reads_two_batches(
    tmp_path: Path,
) -> None:
    caminho = tmp_path / "grande.csv"
    linha = b"11222333000181," + b"N" * 380 + b",o\n"
    with caminho.open("wb") as arquivo:
        arquivo.write(b"cnpj,razao_social,obs\n")
        for _ in range(130):  # ~52 MB
            arquivo.write(linha * 1000)
    assert caminho.stat().st_size > 50_000_000
    fonte = open_companies_csv(caminho)
    antes = _rss_anon_mib()

    gerador = iter_batches(fonte)
    next(gerador)
    next(gerador)
    depois = _rss_anon_mib()
    gerador.close()

    assert depois - antes < 25


def test_unbalanced_quote_after_closing_quote_refuses_the_file(tmp_path: Path) -> None:
    """Aspas mal formadas (`"ACME" LTDA`): comportamento atual, o arquivo todo é recusado."""
    fonte = open_companies_csv(_arquivo(tmp_path, b'cnpj,razao_social\n1,"ACME" LTDA\n'))

    with pytest.raises(ImportFileError) as erro:
        list(iter_batches(fonte))

    assert erro.value.code == IMPORT_CSV_PARSE_ERROR


def test_blank_lines_count_bytes_and_hand_back_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reader_module, "MAX_BATCH_BYTES", 100)
    conteudo = b"cnpj,uf\n1,SC\n" + b"\n" * 1000 + b"2,PR\n"
    fonte = open_companies_csv(_arquivo(tmp_path, conteudo))
    gerador = iter_batches(fonte)

    primeiro = next(gerador)  # sem registros úteis ainda, mas o controle volta antes do fim
    restante = [linha for lote in gerador for linha in lote]

    assert len(primeiro) <= 1
    assert [linha.line for linha in primeiro + restante] == [2, 1003]


def test_importing_reader_does_not_lower_the_global_csv_limit() -> None:
    import subprocess
    import sys

    codigo = (
        "import csv; csv.field_size_limit(10**7); import app.services.ingestion.reader; "
        "assert csv.field_size_limit() == 10**7"
    )
    resultado = subprocess.run([sys.executable, "-c", codigo], check=False, capture_output=True)  # noqa: S603 - comando fixo

    assert resultado.returncode == 0, resultado.stderr
