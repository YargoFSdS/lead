"""Gerador de listas do RadarLead e fixtures estáticas (spec 02 Parte I, I.9 e R18)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.core.normalize import normalize_cnpj
from tests.fixtures.t2.radarlead.builders import (
    MARKER,
    RADARLEAD_HEADER,
    write_generic_csv,
    write_radarlead_csv,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "t2" / "radarlead"
BOM = b"\xef\xbb\xbf"

pytestmark = pytest.mark.R18


def _linhas(path: Path) -> list[list[str]]:
    texto = path.read_bytes().removeprefix(BOM).decode("utf-8")
    return list(csv.reader(texto.splitlines(keepends=False)))


def test_header_has_34_titles_in_the_real_order() -> None:
    assert len(RADARLEAD_HEADER) == 34
    assert RADARLEAD_HEADER[0] == "id"
    assert RADARLEAD_HEADER[29] == "CNPJ"


def test_file_has_bom_and_crlf_only(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, [{"CNPJ": "11.222.333/0001-81"}])
    bruto = caminho.read_bytes()

    assert bruto.startswith(BOM)
    assert b"\n" not in bruto.replace(b"\r\n", b"")


def test_lead_defaults_follow_the_real_layout(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, [{"CNPJ": "11.222.333/0001-81"}])
    cabecalho, dados = _linhas(caminho)

    assert len(cabecalho) == 34
    assert len(dados) == 34
    lead = dict(zip(cabecalho, dados, strict=True))
    assert lead["id"] == "11222333000181"
    assert lead["Estado"] == "confirmado"
    assert lead["Via/Origem"] == "principal (porta1_receita)"
    assert lead["E-mail"] == ""
    assert lead["CNPJ"] == "11.222.333/0001-81"
    outras = [
        v for k, v in lead.items() if k not in {"id", "Estado", "Via/Origem", "E-mail", "CNPJ"}
    ]
    assert len(outras) == 29
    assert set(outras) == {MARKER}


def test_empty_id_and_empty_cnpj_stay_empty(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    write_radarlead_csv(caminho, [{"id": "", "CNPJ": ""}])
    cabecalho, dados = _linhas(caminho)[0], _linhas(caminho)[1]

    assert dict(zip(cabecalho, dados, strict=True))["id"] == ""


def test_cited_cell_keeps_its_value(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    valores = write_radarlead_csv(
        caminho, [{"CNPJ": "11.222.333/0001-81", "Telefone": "(48) 99999-0001"}]
    )
    cabecalho, dados = _linhas(caminho)
    lead = dict(zip(cabecalho, dados, strict=True))

    assert lead["Telefone"] == "(48) 99999-0001"
    assert "(48) 99999-0001" in valores


def test_header_without_email_gives_33_fields_per_row(tmp_path: Path) -> None:
    caminho = tmp_path / "lista.csv"
    sem_email = tuple(c for c in RADARLEAD_HEADER if c != "E-mail")
    write_radarlead_csv(caminho, [{"CNPJ": "11.222.333/0001-81"}], header=sem_email)

    assert [len(linha) for linha in _linhas(caminho)] == [33, 33]


def test_generic_csv_has_plain_header(tmp_path: Path) -> None:
    caminho = tmp_path / "outra.csv"
    write_generic_csv(caminho, ["11222333000181"])

    assert caminho.read_text(encoding="utf-8").splitlines()[0] == "cnpj,razao_social"


def test_static_fixtures_exist_and_match_the_contract() -> None:
    sc = FIXTURES / "SC"
    assert (FIXTURES / "generico" / "outra.csv").is_file()
    assert (sc / "barbearias-SC.json").is_file()
    assert (sc / "RESUMO-SC.md").is_file()

    bruto = (sc / "barbearias-SC.csv").read_bytes()
    assert bruto.startswith(BOM)
    assert b"\r\n" in bruto
    linhas = _linhas(sc / "barbearias-SC.csv")
    cabecalho, dados = linhas[0], linhas[1:]
    assert len(cabecalho) == 34
    assert len(dados) == 10
    assert all(len(linha) == 34 for linha in dados)
    indice_email = cabecalho.index("E-mail")
    indice_cnpj = cabecalho.index("CNPJ")
    for linha in dados:
        email = linha[indice_email]
        assert email == "" or email.lower().endswith(".example")
        if linha[indice_cnpj]:
            normalize_cnpj(linha[indice_cnpj])
