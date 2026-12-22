"""Regras de parte local do e-mail: R2 exata, R3 token, R4 prefixo e R7 marca (spec 05 §8)."""

from __future__ import annotations

import pytest

from app.domain.enums import Department
from app.services.classification.dictionary import LOCAL_TERMS
from app.services.classification.local_rules import match_brand, match_local
from app.services.classification.rules import RuleKind, RuleMatch

ALL_LOCAL_TERMS: tuple[tuple[str, Department], ...] = tuple(
    (term, department) for department, terms in LOCAL_TERMS.items() for term in terms
)
ALL_TERM_STRINGS: tuple[str, ...] = tuple(term for term, _ in ALL_LOCAL_TERMS)

# R4 gerado: termo de 6+ caracteres sem outro termo de 6+ como prefixo próprio.
PREFIX_ALONE_TERMS: tuple[tuple[str, Department], ...] = tuple(
    (term, department)
    for term, department in ALL_LOCAL_TERMS
    if len(term) >= 6
    and not any(
        other != term and len(other) >= 6 and term.startswith(other) for other in ALL_TERM_STRINGS
    )
)
PREFIX_SHORT_TERMS: tuple[str, ...] = tuple(term for term in ALL_TERM_STRINGS if len(term) <= 5)


# R2: parte local exata, gerada do dicionário.
@pytest.mark.parametrize(("term", "department"), ALL_LOCAL_TERMS)
def test_termo_exato_da_parte_local_casa_com_o_departamento_do_termo(
    term: str, department: Department
) -> None:
    assert match_local(f"{term}@empresa.example") == RuleMatch(RuleKind.LOCAL_EXACT, department)


@pytest.mark.parametrize(
    ("value", "department"),
    [
        ("r.h@empresa.example", Department.HUMAN_RESOURCES),
        ("recursos.humanos@empresa.example", Department.HUMAN_RESOURCES),
        ("contas.a.pagar@empresa.example", Department.FINANCE),
        ("vendas2@empresa.example", Department.SALES),
        ("RH@empresa.example", Department.HUMAN_RESOURCES),
        ("cobrança@empresa.example", Department.FINANCE),
        ("financeiro+boletos@empresa.example", Department.FINANCE),
        ("compras_@empresa.example", Department.PROCUREMENT),
    ],
)
def test_juncao_de_tokens_casa_como_parte_local_exata(value: str, department: Department) -> None:
    assert match_local(value) == RuleMatch(RuleKind.LOCAL_EXACT, department)


# R3: token isolado dentro da parte local.
@pytest.mark.parametrize(
    ("value", "department"),
    [
        ("rh.sp@empresa.example", Department.HUMAN_RESOURCES),
        ("filial.financeiro@empresa.example", Department.FINANCE),
        ("sp.vendas.rj@empresa.example", Department.SALES),
    ],
)
def test_termo_em_qualquer_posicao_casa_como_token(value: str, department: Department) -> None:
    assert match_local(value) == RuleMatch(RuleKind.LOCAL_TOKEN, department)


def test_dois_especificos_vence_o_da_esquerda_fiscal_financeiro() -> None:
    assert match_local("fiscal.financeiro@empresa.example") == RuleMatch(
        RuleKind.LOCAL_TOKEN, Department.TAX
    )


def test_dois_especificos_vence_o_da_esquerda_financeiro_fiscal() -> None:
    assert match_local("financeiro.fiscal@empresa.example") == RuleMatch(
        RuleKind.LOCAL_TOKEN, Department.FINANCE
    )


@pytest.mark.parametrize(
    "value", ["contato.vendas@empresa.example", "vendas.contato@empresa.example"]
)
def test_geral_mais_especifico_em_qualquer_ordem_vence_o_especifico(value: str) -> None:
    assert match_local(value) == RuleMatch(RuleKind.LOCAL_TOKEN, Department.SALES)


@pytest.mark.parametrize("value", ["contato.sp@empresa.example", "info.contato@empresa.example"])
def test_so_geral_casa_como_token_geral(value: str) -> None:
    assert match_local(value) == RuleMatch(RuleKind.LOCAL_TOKEN, Department.GENERAL)


# R4: prefixo em token único.
@pytest.mark.parametrize(("term", "department"), PREFIX_ALONE_TERMS)
def test_termo_de_seis_ou_mais_com_dois_caracteres_extras_casa_por_prefixo(
    term: str, department: Department
) -> None:
    assert match_local(f"{term}zz@empresa.example") == RuleMatch(RuleKind.LOCAL_PREFIX, department)


@pytest.mark.parametrize(("term", "department"), PREFIX_ALONE_TERMS)
def test_termo_de_seis_ou_mais_com_um_caractere_extra_nao_casa_por_prefixo(
    term: str, department: Department
) -> None:
    assert match_local(f"{term}z@empresa.example") is None


@pytest.mark.parametrize("term", PREFIX_SHORT_TERMS)
def test_termo_curto_nunca_casa_por_prefixo(term: str) -> None:
    assert match_local(f"{term}zz@empresa.example") is None


@pytest.mark.parametrize(
    ("value", "department"),
    [
        ("vendasrj@empresa.example", Department.SALES),
        ("financeirosp@empresa.example", Department.FINANCE),
        ("comprasmatriz@empresa.example", Department.PROCUREMENT),
        ("contabilidadesp@empresa.example", Department.ACCOUNTING),
    ],
)
def test_prefixo_fixo_casa_com_o_departamento_certo(value: str, department: Department) -> None:
    assert match_local(value) == RuleMatch(RuleKind.LOCAL_PREFIX, department)


def test_prefixo_com_um_caractere_extra_nao_casa() -> None:
    assert match_local("vendasx@empresa.example") is None


def test_mais_de_um_token_nunca_casa_por_prefixo() -> None:
    assert match_local("vendasrj.sp@empresa.example") is None


@pytest.mark.parametrize(
    "value",
    [
        "titulos@empresa.example",
        "rhodes@empresa.example",
        "sacolas@empresa.example",
        "admirar@empresa.example",
        "tigre@empresa.example",
        "itau@empresa.example",
        "cvale@empresa.example",
        "nfts@empresa.example",
        "dpaula@empresa.example",
        "xpto@empresa.example",
        "lojacentro@empresa.example",
        "xpto123@empresa.example",
        "joao.silva@empresa.example",
    ],
)
def test_parte_local_sem_termo_nao_casa(value: str) -> None:
    assert match_local(value) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", None),
        ("@empresa.example", None),
        ("vendas", RuleMatch(RuleKind.LOCAL_EXACT, Department.SALES)),
        ("a@b@empresa.example", None),
        ("...", None),
    ],
)
def test_valor_malformado_nao_levanta_excecao(value: str, expected: RuleMatch | None) -> None:
    assert match_local(value) == expected


# R7: marca no e-mail com o domínio do site.
def test_marca_no_e_mail_de_provedor_casa_com_o_site() -> None:
    assert match_brand("empresaexemplo@mailgratis.example", "empresaexemplo.example") == RuleMatch(
        RuleKind.LOCAL_BRAND, Department.GENERAL
    )


def test_marca_com_hifen_no_site_casa() -> None:
    assert match_brand("empresaexemplo@mailgratis.example", "empresa-exemplo.example") == RuleMatch(
        RuleKind.LOCAL_BRAND, Department.GENERAL
    )


def test_marca_contida_na_parte_local_com_sufixo_casa() -> None:
    assert match_brand(
        "empresaexemplo.rj@mailgratis.example", "empresaexemplo.example"
    ) == RuleMatch(RuleKind.LOCAL_BRAND, Department.GENERAL)


def test_rotulo_do_site_com_quatro_caracteres_nao_casa() -> None:
    assert match_brand("lojas@mailgratis.example", "loja.example") is None


def test_sem_site_registrado_nao_casa() -> None:
    assert match_brand("empresaexemplo@mailgratis.example", None) is None


def test_site_de_outra_empresa_nao_casa() -> None:
    assert match_brand("empresaexemplo@mailgratis.example", "outraempresa.example") is None


def test_marca_casa_sem_diferenciar_maiusculas_no_site() -> None:
    assert match_brand("empresaexemplo@mailgratis.example", "EmpresaExemplo.example") == RuleMatch(
        RuleKind.LOCAL_BRAND, Department.GENERAL
    )
