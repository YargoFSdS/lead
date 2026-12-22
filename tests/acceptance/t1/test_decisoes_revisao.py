"""Decisões de revisão (spec 01, R15, R17 a R20): cenários ativados em T1-04.

Os steps deste `.feature` ficam aqui. Os comuns (arquivo com defeito, erro de arquivo, linha de
relatório, registro FAILED) estão em `conftest.py`. O cenário `@pendente` é declarado e pulado: roda
na Fase 2, com o aplicador real da T8.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy.exc
from pytest_bdd import given, parsers, scenario, scenarios, then, when
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import AppError
from app.domain.deps import Deps
from app.domain.enums import ImportKind, ImportStatus
from app.domain.models import ReviewDecisionRow
from app.repositories.models import ImportRow
from app.services.ingestion import runner
from tests.acceptance.t1._arquivos import escreve_csv, fila_de_revisao
from tests.acceptance.t1._banco import Banco
from tests.acceptance.t1.conftest import T1State
from tests.conftest import Fakes

_FIXTURES_T1 = Path(__file__).resolve().parents[2] / "fixtures" / "t1"
_COLUNAS_MINIMO = ["company_domain_id", "decisao", "motivo_decisao"]
_NOME_FILA = "fila-revisao.csv"
_MARCADOR_CONTEXTO = "MARCADOR-CONTEXTO"

# Variações de formato da fila de 19 colunas (spec 01 R18; nomes são os do `.feature`).
_VARIACOES_FILA: dict[str, dict[str, Any]] = {
    "separada por vírgula": {},
    "separada por ponto e vírgula": {"delimitador": ";"},
    "com BOM UTF-8 e quebras de linha CRLF": {"bom": True, "crlf": True},
    "com as colunas reordenadas pela planilha": {"colunas_reordenadas": True},
    "com o cabeçalho em maiúsculas": {"cabecalho_maiusculas": True},
}

_RESPOSTA = re.compile(r'linha (\d+) (?:(aplicada|sem alteração|ignorada)|rejeitada por "([^"]*)")')
_RESULTADO = {"aplicada": "applied", "sem alteração": "unchanged", "ignorada": "skipped"}


@pytest.mark.skip(reason="@pendente: Fase 2, com o aplicador real da T8")
@scenario(
    "t1/decisoes_revisao.feature",
    "de ponta a ponta, CONFIRMAR no arquivo confirma o vínculo em revisão",
)
def test_ponta_a_ponta_pendente() -> None:
    """Cenário @pendente: pulado nesta fase."""


scenarios("t1/decisoes_revisao.feature")


# --- auxiliares (sem decorador de step) -----------------------------------------------------


def _grava(
    t1: T1State,
    nome: str,
    cabecalho: list[str],
    linhas: list[dict[str, str]],
) -> None:
    caminho = t1.arquivos / nome.lstrip("/")
    t1.cells[nome] = escreve_csv(caminho, cabecalho, linhas)
    t1.files[nome] = caminho
    t1.last_file = nome


def _ultimo(t1: T1State) -> str:
    assert t1.last_file is not None, "nenhum arquivo foi criado antes neste cenário"
    return t1.last_file


def _minimo() -> list[dict[str, str]]:
    with (_FIXTURES_T1 / "revisao_minimo.csv").open(newline="", encoding="utf-8") as arquivo:
        return list(csv.DictReader(arquivo))


def _importa_revisao(
    t1: T1State, deps: Deps, run: Callable[..., Any], clock: FrozenClock, nome: str
) -> None:
    """Chama `run_review_import` com o arquivo do cenário; guarda o resumo ou o erro em `t1`."""
    t1.last_file = nome
    t1.error = None
    with t1.files[nome].open("rb") as stream:
        try:
            resumo = run(runner.run_review_import(deps, stream=stream, filename=nome))
        except NotImplementedError:
            raise
        except Exception as exc:
            t1.error = exc
        else:
            t1.summaries.append(resumo)
    clock.advance(60)


def _esperadas_da_fixture() -> list[tuple[int, str, str, str | None]]:
    """Linhas de decisão da fila de 19 colunas: (linha, company_domain_id, decisão, motivo)."""
    with (_FIXTURES_T1 / "revisao_fila_19_colunas.csv").open(newline="", encoding="utf-8") as f:
        dados = list(csv.DictReader(f))
    return [
        (indice, d["company_domain_id"], d["decisao"], d["motivo_decisao"] or None)
        for indice, d in enumerate(dados, start=2)
    ]


def _recebidas(fakes: Fakes) -> list[ReviewDecisionRow]:
    """Linhas da última chamada do aplicador (a T1 chama uma vez por importação)."""
    assert fakes.review_applier.calls, "o aplicador de decisões não foi chamado"
    return list(fakes.review_applier.calls[-1])


def _unica_importacao_de_revisao(db_session: AsyncSession, run: Callable[..., Any]) -> ImportRow:
    importacoes = Banco(db_session, run).importacoes(ImportKind.REVIEW_DECISIONS)
    assert len(importacoes) == 1, f"{len(importacoes)} importações de revisão, não 1"
    return importacoes[0]


def _contadores_do_log(log_lines: list[str]) -> dict[str, int]:
    eventos = [json.loads(linha) for linha in log_lines]
    completos = [e for e in eventos if e.get("event") == "import.completed"]
    assert completos, "o log não tem nenhum evento import.completed"
    return dict(completos[-1].get("counters", {}))


# --- Dado: CSV de revisão e fila exportada -----------------------------------------------------


@given(parsers.re(r'um CSV de revisão "(?P<nome>[^"]*)" com as linhas:'))
def revisao_com_tabela(t1: T1State, nome: str, datatable: list[list[str]]) -> None:
    cabecalho, *dados = datatable
    _grava(t1, nome, cabecalho, [dict(zip(cabecalho, linha, strict=True)) for linha in dados])


@given(parsers.re(r'um CSV de revisão "(?P<nome>[^"]*)" com (?P<n>\d+) linhas de decisão'))
def revisao_com_n_linhas(t1: T1State, nome: str, n: str) -> None:
    linhas = [
        {
            "company_domain_id": f"00000000-0000-4000-8000-{indice:012d}",
            "decisao": "CONFIRMAR",
            "motivo_decisao": "",
        }
        for indice in range(1, int(n) + 1)
    ]
    _grava(t1, nome, _COLUNAS_MINIMO, linhas)


@given(parsers.re(r'um CSV de revisão "(?P<nome>[^"]*)" sem a coluna "(?P<coluna>[^"]*)"'))
def revisao_sem_coluna(t1: T1State, nome: str, coluna: str) -> None:
    cabecalho = [c for c in _COLUNAS_MINIMO if c != coluna]
    linhas = [{c: v for c, v in linha.items() if c != coluna} for linha in _minimo()]
    _grava(t1, nome, cabecalho, linhas)


@given(
    parsers.re(
        r'a fila de revisão exportada com 19 colunas e 2 vínculos, com "decisao" preenchida,'
        r" (?P<variacao>.+)"
    )
)
def revisao_fila_exportada(t1: T1State, variacao: str) -> None:
    caminho = t1.arquivos / _NOME_FILA
    t1.cells[_NOME_FILA] = fila_de_revisao(caminho, **_VARIACOES_FILA[variacao])
    t1.files[_NOME_FILA] = caminho
    t1.last_file = _NOME_FILA


@given(parsers.re(r"o aplicador de decisões responde: (?P<lista>.+)"))
def aplicador_responde(fakes: Fakes, lista: str) -> None:
    encontradas = list(_RESPOSTA.finditer(lista))
    assert len(encontradas) == lista.count("linha "), "resposta do aplicador fora do formato"
    for achada in encontradas:
        linha = int(achada.group(1))
        if achada.group(3) is not None:
            fakes.review_applier.set_outcome(linha, "rejected", reason=achada.group(3))
        else:
            fakes.review_applier.set_outcome(linha, _RESULTADO[achada.group(2)])


@given(parsers.re(r"o aplicador de decisões falha com erro de banco"))
def aplicador_falha(fakes: Fakes) -> None:
    fakes.review_applier.fail_next(sqlalchemy.exc.OperationalError("x", {}, Exception("x")))


@given(parsers.re(r'o CSV de revisão "(?P<nome>[^"]*)" foi importado'))
def revisao_foi_importado(
    t1: T1State, deps: Deps, run: Callable[..., Any], clock: FrozenClock, nome: str
) -> None:
    _importa_revisao(t1, deps, run, clock, nome)
    assert t1.error is None, repr(t1.error)


# --- Quando: importação do CSV de revisão -----------------------------------------------------


@when(parsers.re(r'o CSV de revisão "(?P<nome>[^"]*)" é importado'))
def revisao_e_importado(
    t1: T1State, deps: Deps, run: Callable[..., Any], clock: FrozenClock, nome: str
) -> None:
    _importa_revisao(t1, deps, run, clock, nome)


@when(parsers.re(r"o CSV de revisão é importado"))
def revisao_ultimo_importado(
    t1: T1State, deps: Deps, run: Callable[..., Any], clock: FrozenClock
) -> None:
    _importa_revisao(t1, deps, run, clock, _ultimo(t1))


# --- Então: o que o aplicador recebeu ---------------------------------------------------------


@then(parsers.re(r"o aplicador de decisões recebeu exatamente as linhas:"))
def aplicador_recebeu_exatamente(fakes: Fakes, datatable: list[list[str]]) -> None:
    _cabecalho, *esperadas = datatable
    obtidas = [
        (linha.line, linha.company_domain_id, linha.decision_raw, linha.note)
        for linha in _recebidas(fakes)
    ]
    previstas = [
        (int(numero), dominio, decisao, motivo or None)
        for numero, dominio, decisao, motivo in esperadas
    ]
    assert obtidas == previstas


@then(parsers.re(r"o aplicador de decisões recebeu (?P<n>\d+) linhas"))
def aplicador_recebeu_n_linhas(t1: T1State, fakes: Fakes, n: str) -> None:
    recebidas = _recebidas(fakes)
    assert len(recebidas) == int(n)
    # a fila exportada: as linhas têm de ser as da fixture, em qualquer variação de formato
    if t1.last_file == _NOME_FILA:
        obtidas = [(r.line, r.company_domain_id, r.decision_raw, r.note) for r in recebidas]
        assert obtidas == _esperadas_da_fixture()


@then(
    parsers.re(
        r'o aplicador de decisões recebeu a linha (?P<linha>\d+) com o motivo "(?P<motivo>[^"]*)"'
    )
)
def aplicador_recebeu_motivo(fakes: Fakes, linha: str, motivo: str) -> None:
    encontradas = [r for r in _recebidas(fakes) if r.line == int(linha)]
    assert len(encontradas) == 1, f"{len(encontradas)} linhas recebidas com o número {linha}"
    assert encontradas[0].note == motivo


@then(parsers.re(r"nenhuma linha recebida traz conteúdo das colunas de contexto"))
def nenhuma_linha_com_contexto(fakes: Fakes) -> None:
    recebidas = _recebidas(fakes)
    assert recebidas, "nenhuma linha foi recebida"
    for linha in recebidas:
        campos = (linha.company_domain_id, linha.decision_raw, linha.note or "")
        assert not any(_MARCADOR_CONTEXTO in campo for campo in campos)


@then(parsers.re(r"o aplicador de decisões não foi chamado"))
def aplicador_nao_chamado(fakes: Fakes) -> None:
    assert fakes.review_applier.calls == []


@then(parsers.re(r"o aplicador de decisões foi chamado (?P<n>\d+) vezes"))
def aplicador_chamado_n_vezes(fakes: Fakes, n: str) -> None:
    assert len(fakes.review_applier.calls) == int(n)


# --- Então: resultado, log e registro da importação --------------------------------------------


@then(
    parsers.re(
        r"a importação de revisão termina COMPLETED com (?P<aceitas>\d+) linhas aceitas"
        r" e (?P<rejeitadas>\d+) rejeitadas"
    )
)
def revisao_termina_completed(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], aceitas: str, rejeitadas: str
) -> None:
    assert t1.error is None, repr(t1.error)
    resumo = t1.summaries[-1]
    linha = _unica_importacao_de_revisao(db_session, run)
    assert linha.id == resumo.import_id
    assert linha.status == ImportStatus.COMPLETED
    assert resumo.accepted_count == int(aceitas) == linha.accepted_count
    assert resumo.rejected_count == int(rejeitadas) == linha.rejected_count
    total = int(aceitas) + int(rejeitadas)
    assert resumo.row_count == total == linha.row_count


@then(
    parsers.re(
        r"o log da importação informa (?P<aplicadas>\d+) aplicada,"
        r" (?P<sem_alteracao>\d+) sem alteração e (?P<ignoradas>\d+) ignorada"
    )
)
def log_informa_decisoes(
    log_lines: list[str], aplicadas: str, sem_alteracao: str, ignoradas: str
) -> None:
    contadores = _contadores_do_log(log_lines)
    assert contadores.get("import.review_applied", 0) == int(aplicadas)
    assert contadores.get("import.review_unchanged", 0) == int(sem_alteracao)
    assert contadores.get("import.review_skipped", 0) == int(ignoradas)


@then(
    parsers.re(
        r"existem? exatamente (?P<n>\d+) importaç(?:ão|ões) de decisões de revisão registradas?"
    )
)
def importacoes_de_revisao_registradas(
    db_session: AsyncSession, run: Callable[..., Any], n: str
) -> None:
    assert len(Banco(db_session, run).importacoes(ImportKind.REVIEW_DECISIONS)) == int(n)


@then(parsers.re(r"o erro é propagado"))
def erro_propagado(t1: T1State, fakes: Fakes) -> None:
    assert t1.error is not None, "nenhum erro foi propagado"
    assert not isinstance(t1.error, AppError), repr(t1.error)
    # o erro é o que o fake levantou (OperationalError), não outro qualquer do runner
    assert isinstance(t1.error, sqlalchemy.exc.OperationalError), repr(t1.error)
    assert len(fakes.review_applier.calls) == 1, "o aplicador devia ter sido chamado uma vez"


@then(parsers.re(r"nenhuma importação de decisões de revisão fica COMPLETED"))
def nenhuma_revisao_completed(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    importacoes = Banco(db_session, run).importacoes(ImportKind.REVIEW_DECISIONS)
    assert all(linha.status != ImportStatus.COMPLETED for linha in importacoes)


@then(parsers.re(r'o relatório da importação e o log não contêm "(?P<texto>[^"]*)"'))
def relatorio_e_log_sem_texto(
    t1: T1State, db_session: AsyncSession, run: Callable[..., Any], texto: str
) -> None:
    t1.bruto.exige_importacao_logada()
    linha = _unica_importacao_de_revisao(db_session, run)
    relatorio = json.dumps(linha.rejected_report, ensure_ascii=False)
    assert texto not in relatorio, "texto no relatório da importação"
    assert not t1.bruto.contem(texto), "texto no log"
