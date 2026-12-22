"""Caminhos fixos da T5 (spec 00 §5.9; spec 05 §5 e §8 test_classifier_contract e test_score).

Confere que `build_contact_classifier` e `score_contact` estão ligados ao código real, que as
assinaturas não mudaram, que o score é igual ao total do breakdown, que a saída do classificador
não tem o `looks_personal` e que os pacotes T5 só importam o que a spec permite.
Sem banco, rede ou relógio.
"""

from __future__ import annotations

import ast
import inspect
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.core.settings import Settings
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    EmailCheckStatus,
    EvidenceSourceType,
    IdentityBasis,
    PhoneCheckStatus,
)
from app.domain.models import ContactClassification, ContactScoreInput, ExtractedContact
from app.services.classification.classifier import (
    RuleBasedContactClassifier,
    build_contact_classifier,
)
from app.services.scoring.score import score_breakdown, score_contact

RAIZ = Path(__file__).resolve().parents[3]
AGORA = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def _score_input(**mudancas: Any) -> ContactScoreInput:
    base: dict[str, Any] = {
        "contact_type": ContactType.EMAIL,
        "origin": ContactOrigin.SITE,
        "has_evidence": True,
        "suppressed": False,
        "identity_basis": IdentityBasis.CNPJ_EXACT,
        "published_on_company_domain": True,
        "check_status": EmailCheckStatus.DELIVERABLE,
        "check_expires_at": AGORA + timedelta(days=1),
        "now": AGORA,
        "department": Department.SALES,
        "department_confidence": 0.95,
        "looks_personal": False,
        "deobfuscated": False,
    }
    base.update(mudancas)
    return ContactScoreInput(**base)


CINCO_ENTRADAS: tuple[ContactScoreInput, ...] = (
    _score_input(),
    _score_input(origin=None),
    _score_input(suppressed=True),
    _score_input(
        contact_type=ContactType.PHONE,
        check_status=PhoneCheckStatus.INVALID,
        department=Department.GENERAL,
        identity_basis=IdentityBasis.NONE,
    ),
    _score_input(
        origin=ContactOrigin.REGISTRY,
        has_evidence=False,
        check_status=EmailCheckStatus.UNDELIVERABLE,
        department=Department.UNKNOWN,
        department_confidence=0.0,
    ),
)


def test_build_contact_classifier_devolve_o_classificador_por_regras(settings: Settings) -> None:
    classificador = build_contact_classifier(settings)
    assert isinstance(classificador, RuleBasedContactClassifier)


def test_assinatura_do_caminho_fixo_nao_mudou() -> None:
    assert list(inspect.signature(build_contact_classifier).parameters) == ["settings"]
    assert list(inspect.signature(score_contact).parameters) == ["data"]


def test_score_contact_devolve_int_igual_ao_total_do_breakdown() -> None:
    for entrada in CINCO_ENTRADAS:
        total = score_contact(entrada)
        assert isinstance(total, int)
        assert total == score_breakdown(entrada).total


def test_saida_do_classificador_nao_tem_looks_personal(settings: Settings) -> None:
    contato = ExtractedContact(
        type=ContactType.EMAIL,
        normalized_value="vendas@empresaexemplo.example",
        page_url="https://empresaexemplo.example/contato",
        source_type=EvidenceSourceType.MAILTO,
    )
    saida = build_contact_classifier(settings).classify(contato)
    assert isinstance(saida, ContactClassification)
    assert not hasattr(saida, "looks_personal")


def _arquivos_do_pacote(pacote: str) -> list[Path]:
    return sorted((RAIZ / "app" / "services" / pacote).glob("*.py"))


def _modulos_importados(arquivo: Path) -> list[tuple[str, int]]:
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"), filename=str(arquivo))
    achados: list[tuple[str, int]] = []
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            achados.extend((alias.name, 0) for alias in no.names)
        elif isinstance(no, ast.ImportFrom):
            achados.append((no.module or "", no.level))
    return achados


def _permitido(modulo: str, nivel: int, pacote: str) -> bool:
    if nivel > 0:  # importação relativa fica dentro do próprio pacote
        return True
    if modulo.split(".")[0] in sys.stdlib_module_names:
        return True
    if modulo == "app.domain" or modulo.startswith("app.domain."):
        return True
    if modulo == "app.core.settings":
        return True
    return modulo == pacote or modulo.startswith(pacote + ".")


@pytest.mark.parametrize("pacote", ["classification", "scoring"])
def test_pacote_so_importa_biblioteca_padrao_domain_settings_e_o_proprio(pacote: str) -> None:
    nome_do_pacote = f"app.services.{pacote}"
    arquivos = _arquivos_do_pacote(pacote)
    assert arquivos, f"nenhum arquivo em {nome_do_pacote}"
    for arquivo in arquivos:
        for modulo, nivel in _modulos_importados(arquivo):
            assert modulo.split(".")[0] not in {"logging", "time"}, (arquivo.name, modulo)
            assert _permitido(modulo, nivel, nome_do_pacote), (arquivo.name, modulo)
