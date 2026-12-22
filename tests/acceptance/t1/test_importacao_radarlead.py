"""Importação da lista do RadarLead (spec 01, R21 a R28 e ADR-0008): cenários ativados em T1-05.

Os steps que só este `.feature` usa ficam aqui. Os compartilhados (importar, banco, log, comando)
estão em `conftest.py`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pytest_bdd import given, parsers, scenarios

from tests.acceptance.t1._arquivos import escreve_radarlead, leads_ficticios
from tests.fixtures.cnpj import CnpjFactory, format_cnpj

if TYPE_CHECKING:
    from tests.acceptance.t1.conftest import T1State

scenarios("t1/importacao_radarlead.feature")


def _grava_leads(
    t1: T1State, nome: str, leads: list[dict[str, str]], sem_coluna: str | None = None
) -> None:
    caminho = t1.arquivos / nome.lstrip("/")
    t1.cells[nome] = escreve_radarlead(caminho, leads, sem_coluna=sem_coluna)
    t1.files[nome] = caminho
    t1.rows[nome] = [dict(lead) for lead in leads]
    t1.last_file = nome


@given(parsers.re(r'um arquivo do RadarLead "(?P<nome>[^"]*)" com os leads:'))
def t1_radarlead_com_tabela(t1: T1State, nome: str, datatable: list[list[str]]) -> None:
    cabecalho, *dados = datatable
    _grava_leads(t1, nome, [dict(zip(cabecalho, linha, strict=True)) for linha in dados])


@given(
    parsers.re(
        r'um arquivo do RadarLead "(?P<nome>[^"]*)" com (?P<n>\d+) leads fictícios de CNPJ válido'
    )
)
def t1_radarlead_ficticios(t1: T1State, cnpj_factory: CnpjFactory, nome: str, n: str) -> None:
    _grava_leads(t1, nome, leads_ficticios(cnpj_factory, int(n)))


@given(
    parsers.re(
        r'um arquivo do RadarLead "(?P<nome>[^"]*)" com os mesmos (?P<n>\d+) leads'
        r" e mais (?P<m>\d+) leads novos"
    )
)
def t1_radarlead_mesmos_e_novos(
    t1: T1State, cnpj_factory: CnpjFactory, nome: str, n: str, m: str
) -> None:
    anterior = t1.last_file
    assert anterior is not None, "nenhum arquivo foi criado antes neste cenário"
    leads = list(t1.rows[anterior])
    assert len(leads) == int(n), f"o arquivo anterior tem {len(leads)} leads, não {n}"
    leads += leads_ficticios(cnpj_factory, int(m), inicio=int(n) + 1)
    _grava_leads(t1, nome, leads)


@given(
    parsers.re(
        r'um arquivo CSV "(?P<nome>[^"]*)" com o cabeçalho do RadarLead'
        r' sem a coluna "(?P<coluna>[^"]*)" e 1 lead com e-mail "(?P<email>[^"]*)"'
    )
)
def t1_radarlead_sem_coluna(
    t1: T1State, cnpj_factory: CnpjFactory, nome: str, coluna: str, email: str
) -> None:
    # sem Telefone nem WhatsApp: a empresa do arquivo tem de ficar sem contato nenhum
    lead = {"CNPJ": format_cnpj(cnpj_factory.numeric()), "E-mail": email}
    _grava_leads(t1, nome, [lead], sem_coluna=coluna)
