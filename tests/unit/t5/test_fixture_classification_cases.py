"""Forma da fixture classification_cases.csv (spec 05, §9; plano T5-05).

Só confere a forma e a coerência interna do arquivo. Não chama o classificador: o valor
esperado vem da spec e foi digitado à mão.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Final

from app.domain.enums import Department, PageKind

FIXTURE: Final = Path(__file__).parents[2] / "fixtures" / "t5" / "classification_cases.csv"
HEADER: Final = "type,value,context,structured_hint,page_kind,site,department,confidence,rule_id"
CONFIDENCES: Final = frozenset({0.0, 0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.95})
CONFIDENCE_BY_KIND: Final = {
    "local-exact": 0.95,
    "local-token": 0.85,
    "local-prefix": 0.75,
    "structured": 0.80,
    "context-label": 0.70,
    "local-brand": 0.60,
    "page-kind": 0.50,
}
RULE_KINDS: Final = "|".join(CONFIDENCE_BY_KIND)
PHONE_RE: Final = re.compile(r"^\+55\d{10,11}$")


def _rows() -> list[dict[str, str]]:
    with FIXTURE.open(encoding="utf-8", newline="") as arquivo:
        return list(csv.DictReader(arquivo))


def test_cabecalho_e_exatamente_o_da_spec() -> None:
    with FIXTURE.open(encoding="utf-8", newline="") as arquivo:
        primeira = arquivo.readline().rstrip("\r\n")
    assert primeira == HEADER


def test_tem_pelo_menos_150_linhas() -> None:
    assert len(_rows()) >= 150


def test_tipo_page_kind_departamento_e_confianca_sao_validos() -> None:
    rows = _rows()
    validos_pagina = {""} | {pagina.value for pagina in PageKind}
    for row in rows:
        assert row["type"] in {"EMAIL", "PHONE"}
        assert row["page_kind"] in validos_pagina
        assert row["department"] in {dep.value for dep in Department}
        assert float(row["confidence"]) in CONFIDENCES
    vazias = [row for row in rows if row["page_kind"] == ""]
    assert len(vazias) >= 2


def test_rule_id_vazio_se_e_so_se_unknown() -> None:
    for row in _rows():
        if row["department"] == "UNKNOWN":
            assert row["rule_id"] == ""
            assert float(row["confidence"]) == 0.0
        else:
            assert row["rule_id"] != ""


def test_rule_id_casa_tipo_departamento_e_confianca_da_linha() -> None:
    for row in _rows():
        if row["rule_id"] == "":
            continue
        padrao = rf"^cls-v1/({RULE_KINDS})/{re.escape(row['department'])}$"
        casamento = re.fullmatch(padrao, row["rule_id"])
        assert casamento is not None, row["rule_id"]
        assert float(row["confidence"]) == CONFIDENCE_BY_KIND[casamento.group(1)]


def test_todos_os_departamentos_e_tipos_de_regra_aparecem() -> None:
    rows = _rows()
    departamentos = {row["department"] for row in rows}
    assert departamentos == {dep.value for dep in Department}
    tipos = {row["rule_id"].split("/")[1] for row in rows if row["rule_id"] != ""}
    assert tipos == set(CONFIDENCE_BY_KIND)
    assert any(row["department"] == "UNKNOWN" for row in rows)


def test_enderecos_e_telefones_sao_ficticios_e_contexto_cabe() -> None:
    for row in _rows():
        if row["type"] == "EMAIL":
            assert row["value"].endswith(("@empresa.example", "@mailgratis.example"))
        else:
            assert PHONE_RE.fullmatch(row["value"]), row["value"]
        assert len(row["context"]) <= 300
