"""Tabela de decisão (spec 03, §6.4, R19–R29 e R55; §8 test_decision.py). Funções puras."""

import itertools
import re

import pytest

from app.domain.enums import DomainLinkStatus, DomainSource
from app.services.domain_discovery.blocklist import BlockCategory
from app.services.domain_discovery.decision import (
    EvidenceSummary,
    RuleDecision,
    decide,
    overrides_llm_confirmation,
)

FORTES = [DomainSource.INFORMED, DomainSource.IMPORT_EMAIL, DomainSource.REGISTRY_EMAIL]
FRACAS = [DomainSource.GROUP, DomainSource.HEURISTIC, DomainSource.SEARCH]
TODAS_ORIGENS = [*FORTES, *FRACAS]

MOTIVO = re.compile(r"^[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?$")


def resumo(
    *,
    readable: bool = True,
    exact: bool = False,
    same_root: bool = False,
    other_root: bool = False,
    distinct: int = 0,
    name_score: float | None = None,
    too_generic: bool = False,
) -> EvidenceSummary:
    return EvidenceSummary(
        readable=readable,
        cnpj_exact=exact,
        cnpj_same_root=same_root,
        cnpj_other_root=other_root,
        distinct_cnpj_roots=distinct,
        name_score=name_score,
        name_too_generic=too_generic,
    )


def esperado(
    status: DomainLinkStatus,
    inherited: bool,
    confidence: float,
    reasons: tuple[str, ...],
) -> RuleDecision:
    return RuleDecision(status=status, inherited=inherited, confidence=confidence, reasons=reasons)


# --- Linhas da tabela, uma a uma, para cada origem ---------------------------


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_r25_blocklist_rejeita_mesmo_com_cnpj_exato(origem: DomainSource) -> None:
    out = decide(
        resumo(exact=True, name_score=0.99),
        origem,
        block_category=BlockCategory.SOCIAL,
        shared=False,
    )
    assert out == esperado(DomainLinkStatus.REJECTED, False, 0.0, ("BLOCKLISTED:SOCIAL",))


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_r29_pagina_ilegivel_vira_candidate(origem: DomainSource) -> None:
    out = decide(resumo(readable=False), origem, block_category=None, shared=False)
    assert out == esperado(DomainLinkStatus.CANDIDATE, False, 0.0, ("NO_READABLE_PAGE",))


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_r29_ilegivel_na_blocklist_vira_rejected(origem: DomainSource) -> None:
    out = decide(
        resumo(readable=False),
        origem,
        block_category=BlockCategory.AGGREGATOR,
        shared=False,
    )
    assert out == esperado(DomainLinkStatus.REJECTED, False, 0.0, ("BLOCKLISTED:AGGREGATOR",))


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_r19_cnpj_exato_confirma(origem: DomainSource) -> None:
    out = decide(resumo(exact=True), origem, block_category=None, shared=False)
    assert out == esperado(DomainLinkStatus.CONFIRMED, False, 0.99, ("CNPJ_EXACT",))


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_r20_mesma_raiz_confirma_herdado(origem: DomainSource) -> None:
    out = decide(resumo(same_root=True), origem, block_category=None, shared=False)
    assert out == esperado(DomainLinkStatus.CONFIRMED, True, 0.95, ("CNPJ_SAME_ROOT",))


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_r23_so_outra_raiz_rejeita(origem: DomainSource) -> None:
    out = decide(resumo(other_root=True), origem, block_category=None, shared=False)
    assert out == esperado(DomainLinkStatus.REJECTED, False, 0.0, ("CNPJ_OTHER_ROOT",))


@pytest.mark.parametrize("origem", FORTES)
def test_r21_nome_compativel_origem_forte_confirma(origem: DomainSource) -> None:
    out = decide(resumo(name_score=0.92), origem, block_category=None, shared=False)
    assert out == esperado(
        DomainLinkStatus.CONFIRMED,
        False,
        0.85,
        ("NAME_COMPATIBLE", "STRONG_ORIGIN", "NAME_SCORE:0.92"),
    )


@pytest.mark.parametrize("origem", FRACAS)
def test_r22_nome_compativel_origem_fraca_vai_para_revisao(origem: DomainSource) -> None:
    out = decide(resumo(name_score=0.92), origem, block_category=None, shared=False)
    assert out == esperado(
        DomainLinkStatus.REVIEW_REQUIRED,
        False,
        0.50,
        ("NAME_COMPATIBLE", "WEAK_ORIGIN", "NAME_SCORE:0.92"),
    )


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_r24_nada_compativel_rejeita(origem: DomainSource) -> None:
    out = decide(resumo(), origem, block_category=None, shared=False)
    assert out == esperado(DomainLinkStatus.REJECTED, False, 0.0, ("NO_COMPATIBLE_EVIDENCE",))


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_r24_nome_generico_demais_rejeita(origem: DomainSource) -> None:
    out = decide(resumo(too_generic=True), origem, block_category=None, shared=False)
    assert out == esperado(DomainLinkStatus.REJECTED, False, 0.0, ("NAME_TOO_GENERIC",))


@pytest.mark.parametrize("origem", FORTES)
def test_r24_nome_abaixo_do_limiar_nao_e_compativel(origem: DomainSource) -> None:
    out = decide(resumo(name_score=0.50), origem, block_category=None, shared=False)
    assert out == esperado(DomainLinkStatus.REJECTED, False, 0.0, ("NO_COMPATIBLE_EVIDENCE",))


# --- Combinações ------------------------------------------------------------


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_exato_mais_outra_raiz_confirma(origem: DomainSource) -> None:
    out = decide(resumo(exact=True, other_root=True), origem, block_category=None, shared=False)
    assert out.status is DomainLinkStatus.CONFIRMED
    assert out.reasons == ("CNPJ_EXACT",)


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_mesma_raiz_mais_outra_raiz_confirma_herdado(origem: DomainSource) -> None:
    out = decide(resumo(same_root=True, other_root=True), origem, block_category=None, shared=False)
    assert out.status is DomainLinkStatus.CONFIRMED
    assert out.inherited is True


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_nome_compativel_mais_outra_raiz_rejeita(origem: DomainSource) -> None:
    out = decide(
        resumo(other_root=True, name_score=0.92),
        origem,
        block_category=None,
        shared=False,
    )
    assert out == esperado(DomainLinkStatus.REJECTED, False, 0.0, ("CNPJ_OTHER_ROOT",))


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_blocklist_com_cnpj_exato_rejeita_para_toda_origem(origem: DomainSource) -> None:
    out = decide(resumo(exact=True), origem, block_category=BlockCategory.DIRECTORY, shared=False)
    assert out.status is DomainLinkStatus.REJECTED
    assert out.reasons == ("BLOCKLISTED:DIRECTORY",)


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_compartilhado_com_exato_vai_para_revisao(origem: DomainSource) -> None:
    out = decide(resumo(exact=True), origem, block_category=None, shared=True)
    assert out == esperado(
        DomainLinkStatus.REVIEW_REQUIRED,
        False,
        0.99,
        ("CNPJ_EXACT", "DOMAIN_SHARED"),
    )


@pytest.mark.parametrize("origem", FORTES)
def test_compartilhado_com_nome_forte_vai_para_revisao(origem: DomainSource) -> None:
    out = decide(resumo(name_score=0.92), origem, block_category=None, shared=True)
    assert out.status is DomainLinkStatus.REVIEW_REQUIRED
    assert out.reasons == ("NAME_COMPATIBLE", "STRONG_ORIGIN", "NAME_SCORE:0.92", "DOMAIN_SHARED")


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_compartilhado_sem_nada_rejeita(origem: DomainSource) -> None:
    out = decide(resumo(), origem, block_category=None, shared=True)
    assert out == esperado(DomainLinkStatus.REJECTED, False, 0.0, ("NO_COMPATIBLE_EVIDENCE",))


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_tres_raizes_com_exato_confirma(origem: DomainSource) -> None:
    out = decide(resumo(exact=True, distinct=3), origem, block_category=None, shared=False)
    assert out.status is DomainLinkStatus.CONFIRMED


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_quatro_raizes_com_exato_vai_para_revisao(origem: DomainSource) -> None:
    out = decide(resumo(exact=True, distinct=4), origem, block_category=None, shared=False)
    assert out == esperado(
        DomainLinkStatus.REVIEW_REQUIRED,
        False,
        0.99,
        ("CNPJ_EXACT", "MANY_CNPJ_ROOTS"),
    )


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_quatro_raizes_e_compartilhado_acumula_motivos(origem: DomainSource) -> None:
    out = decide(resumo(exact=True, distinct=4), origem, block_category=None, shared=True)
    assert out.status is DomainLinkStatus.REVIEW_REQUIRED
    assert out.reasons == ("CNPJ_EXACT", "MANY_CNPJ_ROOTS", "DOMAIN_SHARED")


@pytest.mark.parametrize("origem", FRACAS)
def test_teto_de_raizes_nao_se_aplica_a_revisao_r22(origem: DomainSource) -> None:
    out = decide(resumo(name_score=0.92, distinct=4), origem, block_category=None, shared=False)
    assert out.status is DomainLinkStatus.REVIEW_REQUIRED
    assert out.reasons == ("NAME_COMPATIBLE", "WEAK_ORIGIN", "NAME_SCORE:0.92")


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_ilegivel_com_compartilhado_nao_confirma(origem: DomainSource) -> None:
    out = decide(resumo(readable=False), origem, block_category=None, shared=True)
    assert out.status is DomainLinkStatus.CANDIDATE


@pytest.mark.parametrize("origem", TODAS_ORIGENS)
def test_ilegivel_nunca_grava_confirmacao(origem: DomainSource) -> None:
    out = decide(resumo(readable=False, exact=True), origem, block_category=None, shared=False)
    assert out.status is DomainLinkStatus.CANDIDATE


def test_grupo_e_tratado_como_origem_fraca() -> None:
    out = decide(resumo(name_score=0.92), DomainSource.GROUP, block_category=None, shared=False)
    assert out.status is DomainLinkStatus.REVIEW_REQUIRED
    assert "WEAK_ORIGIN" in out.reasons


def test_nome_score_com_duas_casas() -> None:
    out = decide(resumo(name_score=0.9), DomainSource.INFORMED, block_category=None, shared=False)
    assert "NAME_SCORE:0.90" in out.reasons


def test_propriedade_bloqueio_ou_compartilhado_nunca_confirma() -> None:
    combinacoes = 0
    for (
        exact,
        same,
        other,
        readable,
        distinct,
        score,
        generic,
        origem,
        block,
        shared,
    ) in itertools.product(
        [False, True],
        [False, True],
        [False, True],
        [False, True],
        [0, 3, 4],
        [None, 0.5, 0.92],
        [False, True],
        TODAS_ORIGENS,
        [None, BlockCategory.AGGREGATOR],
        [False, True],
    ):
        if block is None and not shared:
            continue
        combinacoes += 1
        s = resumo(
            readable=readable,
            exact=exact,
            same_root=same,
            other_root=other,
            distinct=distinct,
            name_score=score,
            too_generic=generic,
        )
        out = decide(s, origem, block_category=block, shared=shared)
        assert out.status is not DomainLinkStatus.CONFIRMED, (s, origem, block, shared)
    assert combinacoes > 0


def test_todo_motivo_casa_o_formato() -> None:
    cenarios = [
        (resumo(readable=False), None, False),
        (resumo(exact=True, distinct=4), None, True),
        (resumo(other_root=True), None, False),
        (resumo(name_score=0.92), None, True),
        (resumo(), None, False),
        (resumo(too_generic=True), None, False),
        (resumo(exact=True), BlockCategory.SOCIAL, False),
        (resumo(name_score=0.92), None, True),
    ]
    for s, block, shared in cenarios:
        for origem in TODAS_ORIGENS:
            out = decide(s, origem, block_category=block, shared=shared)
            for motivo in out.reasons:
                assert MOTIVO.match(motivo), motivo


# --- R55: overrides_llm_confirmation ---------------------------------------


def _rd(status: DomainLinkStatus, reasons: tuple[str, ...]) -> RuleDecision:
    return RuleDecision(status=status, inherited=False, confidence=0.0, reasons=reasons)


@pytest.mark.parametrize(
    ("decisao", "esperado_override"),
    [
        (_rd(DomainLinkStatus.CONFIRMED, ("CNPJ_EXACT",)), True),
        (_rd(DomainLinkStatus.REJECTED, ("BLOCKLISTED:SOCIAL",)), True),
        (_rd(DomainLinkStatus.REJECTED, ("REDIRECT_BLOCKLISTED",)), True),
        (_rd(DomainLinkStatus.REJECTED, ("CNPJ_OTHER_ROOT",)), True),
        (_rd(DomainLinkStatus.REVIEW_REQUIRED, ("CNPJ_EXACT", "MANY_CNPJ_ROOTS")), True),
        (_rd(DomainLinkStatus.REVIEW_REQUIRED, ("CNPJ_EXACT", "DOMAIN_SHARED")), True),
        (
            _rd(
                DomainLinkStatus.REVIEW_REQUIRED,
                ("NAME_COMPATIBLE", "WEAK_ORIGIN", "NAME_SCORE:0.90"),
            ),
            False,
        ),
        (_rd(DomainLinkStatus.REJECTED, ("NO_COMPATIBLE_EVIDENCE",)), False),
        (_rd(DomainLinkStatus.REJECTED, ("NAME_TOO_GENERIC",)), False),
    ],
)
def test_overrides_llm_confirmation_tabela_r55(
    decisao: RuleDecision, esperado_override: bool
) -> None:
    assert overrides_llm_confirmation(decisao) is esperado_override
