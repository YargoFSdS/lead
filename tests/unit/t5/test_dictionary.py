"""Dicionário cls-v1 (spec 05 §6.2; §8 test_dictionary.py)."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from app.domain.enums import Department
from app.services.classification.dictionary import CONTEXT_TERMS, LOCAL_TERMS

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "t5" / "dictionary_cls_v1.json"

DEPARTAMENTOS = [d for d in Department if d is not Department.UNKNOWN]

CONTAGEM_LOCAL = {
    Department.HUMAN_RESOURCES: 30,
    Department.TECHNOLOGY: 22,
    Department.FINANCE: 24,
    Department.TAX: 16,
    Department.ACCOUNTING: 8,
    Department.SALES: 20,
    Department.PROCUREMENT: 14,
    Department.LEGAL: 13,
    Department.ADMIN: 15,
    Department.CUSTOMER_SERVICE: 22,
    Department.GENERAL: 17,
}
CONTAGEM_CONTEXTO = {
    Department.HUMAN_RESOURCES: 18,
    Department.TECHNOLOGY: 13,
    Department.FINANCE: 14,
    Department.TAX: 7,
    Department.ACCOUNTING: 4,
    Department.SALES: 11,
    Department.PROCUREMENT: 5,
    Department.LEGAL: 10,
    Department.ADMIN: 6,
    Department.CUSTOMER_SERVICE: 11,
    Department.GENERAL: 5,
}


def _sem_acento(texto: str) -> str:
    decomposto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def _todos_os_termos(dicionario: dict[Department, tuple[str, ...]]) -> list[str]:
    return [termo for termos in dicionario.values() for termo in termos]


def _por_departamento(dicionario: dict[Department, tuple[str, ...]]) -> dict[str, set[str]]:
    return {dep.value: set(termos) for dep, termos in dicionario.items()}


def test_termos_em_minusculas_sem_acento_e_sem_espaco_nas_pontas() -> None:
    for termo in _todos_os_termos(LOCAL_TERMS) + _todos_os_termos(CONTEXT_TERMS):
        assert _sem_acento(termo) == termo
        assert termo == termo.lower()
        assert termo == termo.strip()


def test_termos_locais_so_tem_letras_minusculas() -> None:
    for termo in _todos_os_termos(LOCAL_TERMS):
        assert re.fullmatch(r"[a-z]+", termo), termo


def test_nenhum_termo_em_dois_departamentos() -> None:
    for dicionario in (LOCAL_TERMS, CONTEXT_TERMS):
        termos = _todos_os_termos(dicionario)
        assert len(termos) == len(set(termos))


def test_todo_departamento_exceto_unknown_tem_termo_nos_dois_dicionarios() -> None:
    for dep in DEPARTAMENTOS:
        assert LOCAL_TERMS.get(dep), dep
        assert CONTEXT_TERMS.get(dep), dep


def test_unknown_nao_tem_termos() -> None:
    assert not LOCAL_TERMS.get(Department.UNKNOWN, ())
    assert not CONTEXT_TERMS.get(Department.UNKNOWN, ())


def test_contagens_de_termos_locais_conferidas_na_spec() -> None:
    for dep, esperado in CONTAGEM_LOCAL.items():
        assert len(LOCAL_TERMS[dep]) == esperado, dep
    assert len(_todos_os_termos(LOCAL_TERMS)) == 201


def test_contagens_de_termos_de_contexto_conferidas_na_spec() -> None:
    for dep, esperado in CONTAGEM_CONTEXTO.items():
        assert len(CONTEXT_TERMS[dep]) == esperado, dep
    assert len(_todos_os_termos(CONTEXT_TERMS)) == 104


def test_termos_de_contexto_curtos_sao_exatamente_os_dez_da_spec() -> None:
    curtos = {t for t in _todos_os_termos(CONTEXT_TERMS) if len(t) <= 3}
    assert curtos == {"rh", "dp", "hr", "ti", "it", "nfe", "tax", "dpo", "adm", "sac"}


def test_presencas_pontuais() -> None:
    assert "suporte" in LOCAL_TERMS[Department.TECHNOLOGY]
    assert "suporte" in CONTEXT_TERMS[Department.TECHNOLOGY]
    assert "faturamento" in LOCAL_TERMS[Department.FINANCE]
    assert "cobranca" in LOCAL_TERMS[Department.FINANCE]
    assert "nfe" in LOCAL_TERMS[Department.TAX]
    assert "xml" in LOCAL_TERMS[Department.TAX]
    assert "licitacoes" in LOCAL_TERMS[Department.SALES]
    assert "cotacao" in LOCAL_TERMS[Department.SALES]
    assert "dpo" in LOCAL_TERMS[Department.LEGAL]
    assert "privacidade" in LOCAL_TERMS[Department.LEGAL]
    assert "lgpd" in LOCAL_TERMS[Department.LEGAL]
    assert "admin" in LOCAL_TERMS[Department.ADMIN]
    assert "nf-e" in CONTEXT_TERMS[Department.TAX]
    assert "pos-venda" in CONTEXT_TERMS[Department.CUSTOMER_SERVICE]


def test_support_nao_e_termo_de_contexto() -> None:
    assert "support" not in _todos_os_termos(CONTEXT_TERMS)


def test_ausencias_de_termos_sem_departamento_na_spec() -> None:
    ausentes = {
        "marketing",
        "comunicacao",
        "imprensa",
        "qualidade",
        "logistica",
        "expedicao",
        "producao",
        "engenharia",
        "manutencao",
        "matriz",
        "filial",
        "loja",
    }
    presentes = set(_todos_os_termos(LOCAL_TERMS)) | set(_todos_os_termos(CONTEXT_TERMS))
    assert not ausentes & presentes


def test_fotografia_bate_com_o_json_cls_v1() -> None:
    foto = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert foto["version"] == "cls-v1"
    assert _por_departamento(LOCAL_TERMS) == {k: set(v) for k, v in foto["local"].items()}
    assert _por_departamento(CONTEXT_TERMS) == {k: set(v) for k, v in foto["context"].items()}
