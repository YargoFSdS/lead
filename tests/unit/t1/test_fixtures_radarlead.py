"""Fixtures do RadarLead (spec 01 §9; docs/provider-contracts.md, seção RadarLead).

Travam o formato que o arquivo real tem: UTF-8 com BOM, CRLF e 34 colunas na ordem do contrato.
Os arquivos são fictícios; nenhum e-mail sai de `.example`.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

_PASTA = Path(__file__).resolve().parents[2] / "fixtures" / "t1" / "radarlead"
_BOM = b"\xef\xbb\xbf"
_NAO_LER = "NAO-LER"
# colunas de docs/provider-contracts.md que nunca são lidas (R27); as 11 de R22 não entram aqui
_NUNCA_LIDAS = {
    "Bairro",
    "Porte",
    "MEI?",
    "Via/Origem",
    "Prova",
    "Tipo Tel",
    "Estado WhatsApp",
    "Tipo E-mail",
    "CNPJ no Site?",
    "Instagram",
    "Facebook",
    "Outras Redes",
    "App Setor",
    "URL App Setor",
    "Unidades/Rede",
    "Parceiros Endereço",
    "Qtd Sócios",
    "Endereço Completo",
    "CEP",
    "Data Abertura",
    "Fonte",
    "Atualizado Em",
}


# cópia literal da lista de docs/provider-contracts.md (RadarLead, 34 colunas, nesta ordem)
_COLUNAS_DO_CONTRATO = [
    "id", "UF", "Município", "Bairro", "Nome", "Porte", "MEI?", "Estado", "Via/Origem", "Prova",
    "Telefone", "Tipo Tel", "Telefone 2", "WhatsApp", "Estado WhatsApp", "E-mail", "Tipo E-mail",
    "Site", "CNPJ no Site?", "Instagram", "Facebook", "Outras Redes", "App Setor", "URL App Setor",
    "Unidades/Rede", "Parceiros Endereço", "Qtd Sócios", "Endereço Completo", "CEP", "CNPJ",
    "Razão Social", "Data Abertura", "Fonte", "Atualizado Em",
]  # fmt: skip


@pytest.fixture(params=["cabecalho_real.csv", "exemplo-SC.csv"])
def arquivo(request: pytest.FixtureRequest) -> Path:
    return _PASTA / request.param


def _linhas(caminho: Path) -> list[list[str]]:
    texto = caminho.read_bytes().removeprefix(_BOM).decode("utf-8")
    return list(csv.reader(io.StringIO(texto, newline="")))


def test_arquivo_comeca_com_bom_utf8(arquivo: Path) -> None:
    assert arquivo.read_bytes().startswith(_BOM)


def test_arquivo_usa_crlf_sem_lf_solto(arquivo: Path) -> None:
    dados = arquivo.read_bytes().removeprefix(_BOM)
    assert b"\n" in dados
    assert dados.count(b"\n") == dados.count(b"\r\n")
    assert b"\n" not in dados.replace(b"\r\n", b"")


def test_arquivo_decodifica_em_utf8(arquivo: Path) -> None:
    arquivo.read_bytes().decode("utf-8")


def test_cabecalho_de_exemplo_igual_ao_real_com_34_colunas() -> None:
    real = _linhas(_PASTA / "cabecalho_real.csv")
    exemplo = _linhas(_PASTA / "exemplo-SC.csv")
    assert len(real) == 1
    assert len(real[0]) == 34
    assert real[0] == _COLUNAS_DO_CONTRATO
    assert exemplo[0] == real[0]


def test_toda_linha_de_exemplo_tem_34_campos() -> None:
    for numero, campos in enumerate(_linhas(_PASTA / "exemplo-SC.csv"), start=1):
        assert len(campos) == 34, f"linha {numero} tem {len(campos)} campos"


def test_nenhum_email_fora_de_example() -> None:
    cabecalho, *dados = _linhas(_PASTA / "exemplo-SC.csv")
    indice = cabecalho.index("E-mail")
    for campos in dados:
        email = campos[indice]
        if email:
            assert email.rpartition("@")[2].endswith(".example"), "e-mail fora de .example"


def test_colunas_nunca_lidas_valem_nao_ler_em_toda_linha() -> None:
    cabecalho, *dados = _linhas(_PASTA / "exemplo-SC.csv")
    indices = [cabecalho.index(nome) for nome in _NUNCA_LIDAS]
    assert len(indices) == 22
    for campos in dados:
        assert all(campos[i] == _NAO_LER for i in indices), campos
