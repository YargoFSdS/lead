"""Leitor da lista do RadarLead: só CNPJ e e-mail, em lotes (spec 02 Parte I, R18; I.8)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.registry.errors import REGISTRY_READ_ERROR, RegistryLoadError
from app.services.registry.list_reader import LIST_BATCH_ROWS, MAX_LINE_BYTES, iter_list_batches
from tests.fixtures.t2.radarlead.builders import MARKER, RADARLEAD_HEADER, write_radarlead_csv

pytestmark = pytest.mark.R18

BOM = b"\xef\xbb\xbf"
SEM_EMAIL = tuple(c for c in RADARLEAD_HEADER if c != "E-mail")


def _lotes(path: Path, **kwargs: int) -> list[list[dict[str, str | None]]]:
    return list(iter_list_batches(path, **kwargs))


def _bruto(path: Path, linhas: list[bytes]) -> Path:
    path.write_bytes(b"".join(linhas))
    return path


def test_three_leads_make_one_batch_with_exactly_cnpj_and_email_keys(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(
        caminho,
        [
            {"CNPJ": "11.222.333/0001-81", "E-mail": "a@empresa.example"},
            {"CNPJ": "11.222.333/0001-81"},
            {"CNPJ": "11.222.333/0001-81"},
        ],
    )

    lotes = _lotes(caminho)

    assert len(lotes) == 1
    assert len(lotes[0]) == 3
    assert all(set(lead) == {"cnpj", "e-mail"} for lead in lotes[0])


def test_no_key_or_value_carries_the_unread_columns(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, [{"CNPJ": "11.222.333/0001-81"}])

    (lote,) = _lotes(caminho)

    for lead in lote:
        assert MARKER not in str(lead)
        assert all(MARKER not in str(chave) for chave in lead)


def test_masked_cnpj_arrives_as_text_and_keeps_leading_zero(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(
        caminho,
        [{"CNPJ": "11.222.333/0001-81"}, {"CNPJ": "00123456000195"}],
    )

    (lote,) = _lotes(caminho)

    assert lote[0]["cnpj"] == "11.222.333/0001-81"
    assert lote[1]["cnpj"] == "00123456000195"


def test_apostrophe_in_email_cell_is_kept_for_records_to_clean(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, [{"CNPJ": "11.222.333/0001-81", "E-mail": "'-x@empresa.example"}])

    (lote,) = _lotes(caminho)

    assert lote[0]["e-mail"] == "'-x@empresa.example"


def test_missing_email_column_gives_none_in_every_row(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(
        caminho,
        [{"CNPJ": "11.222.333/0001-81"}, {"CNPJ": "11.222.333/0001-82"}],
        header=SEM_EMAIL,
    )

    (lote,) = _lotes(caminho)

    assert [lead["e-mail"] for lead in lote] == [None, None]
    assert [lead["cnpj"] for lead in lote] == ["11.222.333/0001-81", "11.222.333/0001-82"]


def test_empty_email_cell_is_empty_or_none(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, [{"CNPJ": "11.222.333/0001-81"}])

    (lote,) = _lotes(caminho)

    assert lote[0]["e-mail"] in ("", None)


def test_five_rows_with_batch_size_two_make_batches_of_two_two_and_one(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, [{"CNPJ": f"11.222.333/0001-{n:02d}"} for n in range(5)])

    lotes = _lotes(caminho, batch_size=2)

    assert [len(lote) for lote in lotes] == [2, 2, 1]


def test_default_batch_size_is_fifty_thousand() -> None:
    assert LIST_BATCH_ROWS == 50_000


def test_semicolon_delimiter_is_detected(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(
        caminho,
        [{"CNPJ": "11.222.333/0001-81", "E-mail": "a@empresa.example"}],
        delimiter=";",
    )

    (lote,) = _lotes(caminho)

    assert lote == [{"cnpj": "11.222.333/0001-81", "e-mail": "a@empresa.example"}]


@pytest.mark.parametrize("com_bom", [True, False])
@pytest.mark.parametrize("quebra", [b"\r\n", b"\n"])
def test_bom_and_line_endings_do_not_change_the_rows(
    tmp_path: Path, com_bom: bool, quebra: bytes
) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, [{"CNPJ": "11.222.333/0001-81"}, {"CNPJ": "11.222.333/0001-82"}])
    bruto = caminho.read_bytes().removeprefix(BOM).replace(b"\r\n", quebra)
    if com_bom:
        bruto = BOM + bruto
    caminho.write_bytes(bruto)

    (lote,) = _lotes(caminho)

    assert [lead["cnpj"] for lead in lote] == ["11.222.333/0001-81", "11.222.333/0001-82"]


def test_short_row_gives_none_for_the_missing_column(tmp_path: Path) -> None:
    caminho = _bruto(
        tmp_path / "lista.csv",
        [b"id,cnpj,e-mail\r\n", b"1,11.222.333/0001-81\r\n"],
    )

    (lote,) = _lotes(caminho)

    assert lote == [{"cnpj": "11.222.333/0001-81", "e-mail": None}]


def test_physical_blank_line_is_skipped(tmp_path: Path) -> None:
    caminho = _bruto(
        tmp_path / "lista.csv",
        [
            b"id,cnpj,e-mail\r\n",
            b"1,11.222.333/0001-81,a@empresa.example\r\n",
            b"\r\n",
            b"2,11.222.333/0001-82,b@empresa.example\r\n",
        ],
    )

    (lote,) = _lotes(caminho)

    assert [lead["cnpj"] for lead in lote] == ["11.222.333/0001-81", "11.222.333/0001-82"]


def test_quoted_comma_in_unread_column_does_not_shift_cnpj_or_email(tmp_path: Path) -> None:
    caminho = _bruto(
        tmp_path / "lista.csv",
        [
            b"id,cnpj,e-mail,endereco\r\n",
            b'1,11.222.333/0001-81,a@empresa.example,"Rua A, 10"\r\n',
        ],
    )

    (lote,) = _lotes(caminho)

    assert lote == [{"cnpj": "11.222.333/0001-81", "e-mail": "a@empresa.example"}]


def test_header_only_file_gives_no_batch(tmp_path: Path) -> None:
    caminho = _bruto(tmp_path / "lista.csv", [b"id,cnpj,e-mail\r\n"])

    assert _lotes(caminho) == []


def test_invalid_utf8_after_two_batches_raises_read_error_without_content(
    tmp_path: Path,
) -> None:
    caminho = _bruto(
        tmp_path / "lista.csv",
        [
            b"id,cnpj,e-mail\r\n",
            b"1,11.222.333/0001-81,a@empresa.example\r\n",
            b"2,11.222.333/0001-82,b@empresa.example\r\n",
            b"3,11.222.333/0001-83,c@empresa.example\r\n",
            b"4,11.222.333/0001-84,d@empresa.example\r\n",
            b"5,\xff\xfe,MARCADOR-LINHA\r\n",
        ],
    )
    lotes = iter_list_batches(caminho, batch_size=2)
    entregues = [next(lotes), next(lotes)]

    with pytest.raises(RegistryLoadError) as info:
        next(lotes)

    assert len(entregues) == 2
    assert str(info.value) == REGISTRY_READ_ERROR
    assert info.value.__cause__ is None
    assert info.value.__context__ is None
    assert "MARCADOR-LINHA" not in repr(info.value)


def test_unclosed_quote_in_the_middle_raises_read_error(tmp_path: Path) -> None:
    caminho = _bruto(
        tmp_path / "lista.csv",
        [
            b"id,cnpj,e-mail\r\n",
            b"1,11.222.333/0001-81,a@empresa.example\r\n",
            b'2,"11.222.333/0001-82,b@empresa.example\r\n',
            b"3,11.222.333/0001-83,c@empresa.example\r\n",
        ],
    )

    with pytest.raises(RegistryLoadError) as info:
        _lotes(caminho)

    assert str(info.value) == REGISTRY_READ_ERROR


def test_physical_line_above_limit_raises_read_error(tmp_path: Path) -> None:
    caminho = _bruto(
        tmp_path / "lista.csv",
        [
            b"id,cnpj,e-mail\r\n",
            b"1,11.222.333/0001-81," + b"a" * (MAX_LINE_BYTES + 10) + b"\r\n",
        ],
    )

    with pytest.raises(RegistryLoadError) as info:
        _lotes(caminho)

    assert str(info.value) == REGISTRY_READ_ERROR


def test_nul_byte_raises_read_error(tmp_path: Path) -> None:
    caminho = _bruto(
        tmp_path / "lista.csv",
        [b"id,cnpj,e-mail\r\n", b"1,11.222.333/0001-81,a\x00b@empresa.example\r\n"],
    )

    with pytest.raises(RegistryLoadError) as info:
        _lotes(caminho)

    assert str(info.value) == REGISTRY_READ_ERROR


def test_quoted_field_with_line_break_is_read_as_one_record(tmp_path: Path) -> None:
    caminho = _bruto(
        tmp_path / "lista.csv",
        [
            b"id,cnpj,e-mail,endereco\r\n",
            b'1,11.222.333/0001-81,a@empresa.example,"Rua A, 10\r\nSala 2"\r\n',
            b"2,11.222.333/0001-82,b@empresa.example,Rua B\r\n",
        ],
    )

    (lote,) = _lotes(caminho)

    assert lote == [
        {"cnpj": "11.222.333/0001-81", "e-mail": "a@empresa.example"},
        {"cnpj": "11.222.333/0001-82", "e-mail": "b@empresa.example"},
    ]


def test_multiline_record_above_limit_raises_read_error(tmp_path: Path) -> None:
    linha = b"x" * 1000 + b"\r\n"
    caminho = _bruto(
        tmp_path / "lista.csv",
        [
            b"id,cnpj,e-mail,endereco\r\n",
            b'1,11.222.333/0001-81,a@empresa.example,"',
            *([linha] * (MAX_LINE_BYTES // len(linha) + 2)),
            b'"\r\n',
        ],
    )

    with pytest.raises(RegistryLoadError) as info:
        _lotes(caminho)

    assert str(info.value) == REGISTRY_READ_ERROR
