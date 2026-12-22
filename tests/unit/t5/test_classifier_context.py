"""Regras de contexto R6/R8 (spec 05 §8, T5-10)."""

from __future__ import annotations

import time

import pytest

from app.domain.enums import Department, PageKind
from app.services.classification.context_rules import (
    match_label,
    match_page_kind,
    match_structured,
)
from app.services.classification.dictionary import CONTEXT_TERMS
from app.services.classification.rules import RuleKind, RuleMatch

_TERMS = [(dep, term) for dep, terms in CONTEXT_TERMS.items() for term in terms]


def _label(dep: Department) -> RuleMatch:
    return RuleMatch(RuleKind.CONTEXT_LABEL, dep)


def _text(term: str) -> str:
    return term.upper() if len(term) <= 3 else term


@pytest.mark.parametrize(("dep", "term"), _TERMS, ids=[t for _, t in _TERMS])
def test_cada_termo_como_rotulo(dep: Department, term: str) -> None:
    assert match_label(_text(term)) == _label(dep)


@pytest.mark.parametrize(("dep", "term"), _TERMS, ids=[t for _, t in _TERMS])
def test_cada_termo_como_estruturado(dep: Department, term: str) -> None:
    assert match_structured(_text(term)) == RuleMatch(RuleKind.STRUCTURED, dep)


@pytest.mark.parametrize(
    "text",
    ["ligue para ti", "fale com o rh", "it works", "nosso sac", "tax free", "Rh"],
)
def test_siglas_minusculas_nao_casam(text: str) -> None:
    assert match_label(text) is None


@pytest.mark.parametrize(
    ("text", "dep"),
    [
        ("RH:", Department.HUMAN_RESOURCES),
        ("Fale com o RH", Department.HUMAN_RESOURCES),
        ("SAC 0800", Department.CUSTOMER_SERVICE),
        ("TI/Suporte", Department.TECHNOLOGY),
    ],
)
def test_siglas_maiusculas_casam(text: str, dep: Department) -> None:
    assert match_label(text) == _label(dep)


@pytest.mark.parametrize(
    ("text", "dep"),
    [
        ("FINANCEIRO", Department.FINANCE),
        ("Financeiro:", Department.FINANCE),
        ("financeiro", Department.FINANCE),
        ("NF-e", Department.TAX),
        ("nf-e", Department.TAX),
        ("Pós-venda", Department.CUSTOMER_SERVICE),
    ],
)
def test_termo_longo_em_qualquer_caixa(text: str, dep: Department) -> None:
    assert match_label(text) == _label(dep)


@pytest.mark.parametrize(
    "text",
    [
        "comercialização",
        "fiscalização",
        "vendaval",
        "comprasse",
        "legalidade",
        "Confira os títulos disponíveis",
        "Sacolas personalizadas",
        "Admiramos nossos clientes",
        "Rua do Comércio, 100",
        "vendas2",
    ],
)
def test_palavra_inteira(text: str) -> None:
    assert match_label(text) is None


@pytest.mark.parametrize(
    ("text", "dep"),
    [
        ("vendas_sul", Department.SALES),
        ("(vendas)", Department.SALES),
        ("vendas/compras", Department.PROCUREMENT),
    ],
)
def test_delimitadores(text: str, dep: Department) -> None:
    assert match_label(text) == _label(dep)


@pytest.mark.parametrize(
    ("text", "dep"),
    [
        ("Comercial: (21) 3555-0142 Financeiro:", Department.FINANCE),
        ("Financeiro e Comercial", Department.SALES),
    ],
)
def test_mais_a_direita_vence(text: str, dep: Department) -> None:
    assert match_label(text) == _label(dep)


@pytest.mark.parametrize(
    ("text", "dep"),
    [
        ("customer support", Department.CUSTOMER_SERVICE),
        ("technical support", Department.TECHNOLOGY),
        ("billing support", Department.FINANCE),
        ("suporte técnico", Department.TECHNOLOGY),
        ("central de atendimento", Department.CUSTOMER_SERVICE),
    ],
)
def test_mesmo_fim_vence_o_mais_longo(text: str, dep: Department) -> None:
    assert match_label(text) == _label(dep)


def test_varias_palavras() -> None:
    assert match_label("recursos   humanos") == _label(Department.HUMAN_RESOURCES)
    assert match_label("contas, a pagar") is None


def test_janela_do_rotulo() -> None:
    assert match_label("Compras: " + "." * 200 + " Financeiro:") == _label(Department.FINANCE)
    assert match_label("Compras:" + " " + "." * 291) is None
    assert match_label("x" * 5 + "Financeiro" + "." * 75) is None


def test_janela_do_hint() -> None:
    assert match_structured("sales " + "x" * 999_994) == RuleMatch(
        RuleKind.STRUCTURED, Department.SALES
    )
    assert match_structured("x" * 90 + " sales") is None


@pytest.mark.parametrize("hint", ["Organization", "ContactPoint", "LocalBusiness", None, ""])
def test_hint_generico(hint: str | None) -> None:
    assert match_structured(hint) is None


def test_conteudo_hostil() -> None:
    assert match_label("\x00\x01 SAC \x1f") == _label(Department.CUSTOMER_SERVICE)
    assert match_label("") is None
    assert match_label("   \t\n ") is None


@pytest.mark.parametrize(
    ("kind", "dep"),
    [
        (PageKind.CAREERS, Department.HUMAN_RESOURCES),
        (PageKind.SUPPORT, Department.CUSTOMER_SERVICE),
        (PageKind.CONTACT, Department.GENERAL),
    ],
)
def test_page_kind(kind: PageKind, dep: Department) -> None:
    assert match_page_kind(kind) == RuleMatch(RuleKind.PAGE_KIND, dep)


@pytest.mark.parametrize(
    "kind", [PageKind.HOME, PageKind.ABOUT, PageKind.PRIVACY, PageKind.OTHER, None]
)
def test_page_kind_sem_inferencia(kind: PageKind | None) -> None:
    assert match_page_kind(kind) is None


def test_tempo_constante() -> None:
    hint = "sales " + "x" * 999_994
    start = time.perf_counter()
    match_structured(hint)
    assert time.perf_counter() - start < 0.05
