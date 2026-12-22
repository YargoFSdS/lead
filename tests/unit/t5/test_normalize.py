"""Normalização da parte local e do texto de contexto (spec 05, §6.1 R1, §8)."""

from __future__ import annotations

import pytest

from app.services.classification.normalize import (
    FoldedText,
    fold_context,
    fold_hint,
    normalize_local,
    strip_accents,
)


@pytest.mark.parametrize(
    ("value", "tokens", "compact"),
    [
        ("RH", ("rh",), "rh"),
        ("rh", ("rh",), "rh"),
        ("recursos.humanos", ("recursos", "humanos"), "recursoshumanos"),
        ("contas_a-pagar", ("contas", "a", "pagar"), "contasapagar"),
        ("vendas2", ("vendas",), "vendas"),
        ("2vendas.sp01", ("vendas", "sp"), "vendassp"),
        ("financeiro+boletos", ("financeiro",), "financeiro"),
        ("cobrança", ("cobranca",), "cobranca"),
        ("...", (), ""),
        ("", (), ""),
        ("123", (), ""),
    ],
)
def test_normaliza_parte_local_sem_arroba(
    value: str, tokens: tuple[str, ...], compact: str
) -> None:
    result = normalize_local(value)
    assert result.tokens == tokens
    assert result.compact == compact


@pytest.mark.parametrize(
    ("value", "tokens", "compact"),
    [
        ("RH@empresa.example", ("rh",), "rh"),
        ("r.h@empresa.example", ("r", "h"), "rh"),
        ("a@b@empresa.example", ("a@b",), "a@b"),
        ("@empresa.example", (), ""),
    ],
)
def test_normaliza_email_inteiro_usa_so_a_parte_local(
    value: str, tokens: tuple[str, ...], compact: str
) -> None:
    result = normalize_local(value)
    assert result.tokens == tokens
    assert result.compact == compact


def test_strip_accents_remove_acentos() -> None:
    assert strip_accents("Jurídico Ação") == "Juridico Acao"


def test_strip_accents_aceita_forma_decomposta() -> None:
    assert strip_accents("Cafe\u0301") == "Cafe"


def test_fold_context_colapsa_espacos_e_preserva_caixa_original() -> None:
    folded = fold_context("  Departamento  FINANCEIRO: ")
    assert folded.cased == "Departamento FINANCEIRO:"
    assert folded.lowered == "departamento financeiro:"
    assert "departamento financeiro" in folded.lowered


def test_fold_context_considera_so_os_ultimos_80_caracteres() -> None:
    folded = fold_context("A" * 120 + "b" * 80)
    assert folded.lowered == "b" * 80


def test_fold_hint_sem_valor_devolve_vazio() -> None:
    assert fold_hint(None) == FoldedText("", "")


def test_fold_hint_considera_so_os_primeiros_80_caracteres() -> None:
    folded = fold_hint("x" * 1_000_000)
    assert len(folded.lowered) == 80


def test_fold_hint_minusculas() -> None:
    assert fold_hint("Customer Service").lowered == "customer service"


@pytest.mark.parametrize(
    "texto",
    [
        "İstanbul RH",
        "ǅ SAC",
        "ﬁnanceiro",
        "texto\x00com\tnulo e tab",
    ],
)
def test_cased_e_lowered_tem_o_mesmo_comprimento(texto: str) -> None:
    folded = fold_context(texto)
    assert len(folded.cased) == len(folded.lowered)


def test_fold_context_colapsa_tabulacao_e_quebra_de_linha_em_um_espaco() -> None:
    folded = fold_context("departamento\t\nfinanceiro")
    assert folded.cased == "departamento financeiro"
    assert folded.lowered == "departamento financeiro"
