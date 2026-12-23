"""Cenários da pós-importação automática (spec 08, R4 item 8; `pos_importacao.feature`).

Os passos de upload e de importador fake vêm de `test_api_imports.py` (pytest-bdd só enxerga os
passos do módulo e os importados). A pós-importação fake é o `FakePostImport` do conftest da T8.
"""

from __future__ import annotations

import json
from typing import Any

from pytest_bdd import given, parsers, scenarios, then

import tests.acceptance.t8.test_api_imports as _passos_de_upload
from tests.acceptance.t8.conftest import T8State, _resposta

# pytest-bdd registra cada passo como uma fixture de nome interno (`pytestbdd_stepdef_...`) no
# módulo que o definiu; importar a função não traz esse registro. Copiamos só os registros de
# passo, nunca os testes, para não coletar de novo os cenários de `api_imports.feature`.
globals().update(
    {
        nome: valor
        for nome, valor in vars(_passos_de_upload).items()
        if nome.startswith("pytestbdd_stepdef_")
    }
)

scenarios("t8/pos_importacao.feature")


# ---------- configuração ----------


@given(parsers.re(r"^a pós-importação fake carrega o cadastro$"))
def pos_importacao_carrega(t8: T8State) -> None:
    t8.post_import.modo = "carrega"


@given(parsers.re(r"^a pós-importação fake não reconhece a lista$"))
def pos_importacao_nao_reconhece(t8: T8State) -> None:
    t8.post_import.modo = "nao_reconhece"


@given(parsers.re(r'^a pós-importação fake falha com o código "(?P<codigo>[^"]*)"$'))
def pos_importacao_falha(t8: T8State, codigo: str) -> None:
    t8.post_import.modo = "falha"
    t8.post_import.codigo = codigo


# ---------- verificações ----------


@then(parsers.re(r'^o corpo tem "(?P<campo>[^"]*)" (?P<valor>verdadeiro|falso|nulo)$'))
def corpo_tem_valor_literal(t8: T8State, campo: str, valor: str) -> None:
    esperado = {"verdadeiro": True, "falso": False, "nulo": None}[valor]
    assert _resposta(t8).json()[campo] is esperado


@then(parsers.re(r"^a pós-importação fake foi chamada (?P<vezes>\d+) (?:vez|vezes)$"))
def pos_importacao_foi_chamada(t8: T8State, vezes: str) -> None:
    assert len(t8.post_import.calls) == int(vezes)


@then(parsers.re(r"^a pós-importação fake não foi chamada$"))
def pos_importacao_nao_foi_chamada(t8: T8State) -> None:
    assert t8.post_import.calls == []


@then(parsers.re(r'^o log tem o evento "(?P<evento>[^"]*)" com o código "(?P<codigo>[^"]*)"$'))
def log_tem_evento_com_codigo(t8: T8State, evento: str, codigo: str) -> None:
    registros: list[Any] = []
    for linha in t8.log:
        try:
            registros.append(json.loads(linha))
        except json.JSONDecodeError:
            continue
    assert any(r.get("event") == evento and r.get("error_code") == codigo for r in registros), (
        f"nenhum evento {evento!r} com código {codigo!r} no log"
    )
