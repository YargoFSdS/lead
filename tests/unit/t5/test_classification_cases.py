"""Regressão do classificador pelo CSV `classification_cases.csv` (spec 05 §8, §9; plano T5-14).

Cada linha de dados vira um caso; o id é o número da linha no arquivo (cabeçalho é a linha 1).
Sem rede, sem banco, sem relógio.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Final

import pytest

from app.domain.enums import ContactType, EvidenceSourceType, PageKind
from app.domain.models import ContactClassification, ExtractedContact
from app.services.classification.classifier import RuleBasedContactClassifier

FIXTURE: Final = Path(__file__).parents[2] / "fixtures" / "t5" / "classification_cases.csv"
PAGE_URL: Final = "https://empresa.example/"
MARCAS: Final = [(personal, deob) for personal in (False, True) for deob in (False, True)]


def _linhas() -> list[tuple[int, dict[str, str]]]:
    with FIXTURE.open(encoding="utf-8", newline="") as arquivo:
        leitor = csv.DictReader(arquivo)
        return [(leitor.line_num, linha) for linha in leitor]


LINHAS: Final = _linhas()


def _contato(
    linha: dict[str, str], *, looks_personal: bool = False, deobfuscated: bool = False
) -> ExtractedContact:
    return ExtractedContact(
        type=ContactType(linha["type"]),
        normalized_value=linha["value"],
        page_url=PAGE_URL,
        page_kind=PageKind(linha["page_kind"]) if linha["page_kind"] else None,
        source_type=EvidenceSourceType.PAGE_TEXT,
        context=linha["context"],
        structured_hint=linha["structured_hint"] or None,
        site_registrable_domain=linha["site"] or None,
        looks_personal=looks_personal,
        deobfuscated=deobfuscated,
    )


@pytest.mark.parametrize(("numero", "linha"), LINHAS, ids=[str(n) for n, _ in LINHAS])
def test_linha_do_csv_dá_departamento_confianca_e_rule_id(
    numero: int, linha: dict[str, str]
) -> None:
    resultado = RuleBasedContactClassifier().classify(_contato(linha))

    assert resultado.department.value == linha["department"]
    assert resultado.confidence == float(linha["confidence"])
    esperado_rule_id = linha["rule_id"] or None
    assert resultado.rule_id == esperado_rule_id


@pytest.mark.parametrize(("numero", "linha"), LINHAS, ids=[str(n) for n, _ in LINHAS])
def test_marcas_looks_personal_e_deobfuscated_nao_mudam_o_resultado(
    numero: int, linha: dict[str, str]
) -> None:
    classificador = RuleBasedContactClassifier()
    resultados = {
        classificador.classify(_contato(linha, looks_personal=personal, deobfuscated=deob))
        for personal, deob in MARCAS
    }

    assert len(resultados) == 1
    assert all(isinstance(r, ContactClassification) for r in resultados)
