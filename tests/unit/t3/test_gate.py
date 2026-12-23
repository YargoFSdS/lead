"""Portão determinístico do matcher (R46, R47)."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.domain.enums import DomainLinkStatus, EvidenceKind, MatchDecision
from app.domain.models import MatchResult
from app.services.company_matching.gate import apply_gate
from app.services.domain_discovery.blocklist import BlockCategory

K = EvidenceKind
PROMPT = "LLM_PROMPT:matcher-v1"


def _res(
    decision: MatchDecision = MatchDecision.CONFIRMED,
    *,
    confidence: float = 0.9,
    evidence_ids: tuple[str, ...] = ("e1",),
    reasons: tuple[str, ...] = (),
) -> MatchResult:
    return MatchResult(
        candidate_id="c1",
        decision=decision,
        confidence=confidence,
        evidence_ids=evidence_ids,
        reasons=reasons,
    )


def _gate(
    result: MatchResult,
    kinds: set[EvidenceKind],
    *,
    block: BlockCategory | None = None,
    shared: bool = False,
):  # type: ignore[no-untyped-def]
    return apply_gate(
        result,
        evidence_kinds=frozenset(kinds),
        rule_reasons=(),
        block_category=block,
        shared=shared,
    )


@pytest.mark.parametrize(
    ("kinds", "expected"),
    [
        ({K.NAME_MATCH, K.CITY_STATE}, ("CORROBORATION:CITY_STATE",)),
        ({K.NAME_MATCH, K.AREA_CODE}, ("CORROBORATION:AREA_CODE",)),
        (
            {K.NAME_MATCH, K.CITY_STATE, K.AREA_CODE},
            ("CORROBORATION:CITY_STATE", "CORROBORATION:AREA_CODE"),
        ),
    ],
)
def test_confirma_com_corroboracao(kinds: set[EvidenceKind], expected: tuple[str, ...]) -> None:
    d = _gate(_res(), kinds)
    assert d.status is DomainLinkStatus.CONFIRMED
    assert d.reasons == ("LLM_CONFIRMED", PROMPT, *expected)


@pytest.mark.parametrize(
    ("kinds", "kw", "result", "code"),
    [
        ({K.NAME_MATCH}, {}, _res(), "GATE_NO_CORROBORATION"),
        ({K.CITY_STATE}, {}, _res(), "GATE_NO_NAME_EVIDENCE"),
        (
            {K.NAME_MATCH, K.CITY_STATE, K.CNPJ_OTHER_ROOT},
            {},
            _res(),
            "GATE_CNPJ_CONFLICT",
        ),
        (
            {K.NAME_MATCH, K.CITY_STATE},
            {"block": BlockCategory.SOCIAL},
            _res(),
            "GATE_BLOCKED_DOMAIN",
        ),
        ({K.NAME_MATCH, K.CITY_STATE}, {"shared": True}, _res(), "GATE_BLOCKED_DOMAIN"),
        ({K.NAME_MATCH, K.CITY_STATE}, {}, _res(evidence_ids=()), "GATE_NO_EVIDENCE_CITED"),
        ({K.NAME_MATCH}, {}, _res(confidence=1.0), "GATE_NO_CORROBORATION"),
    ],
)
def test_rebaixa(kinds: set[EvidenceKind], kw: dict, result: MatchResult, code: str) -> None:  # type: ignore[type-arg]
    d = _gate(result, kinds, **kw)
    assert d.status is DomainLinkStatus.REVIEW_REQUIRED
    assert d.reasons == (code, PROMPT)


def test_ordem_dos_motivos_primeiro_aplicavel() -> None:
    d = _gate(_res(evidence_ids=()), {K.CNPJ_OTHER_ROOT}, shared=True)
    assert d.reasons[0] == "GATE_NO_CORROBORATION"


def test_confianca_baixa_com_corroboracao_confirma() -> None:
    d = _gate(_res(confidence=0.1), {K.NAME_MATCH, K.AREA_CODE})
    assert d.status is DomainLinkStatus.CONFIRMED


def test_rejected() -> None:
    d = _gate(_res(MatchDecision.REJECTED), set())
    assert (d.status, d.reasons) == (DomainLinkStatus.REJECTED, ("LLM_REJECTED", PROMPT))


def test_review_required() -> None:
    d = _gate(_res(MatchDecision.REVIEW_REQUIRED), {K.CITY_STATE})
    assert (d.status, d.reasons) == (DomainLinkStatus.REVIEW_REQUIRED, ("LLM_REVIEW", PROMPT))


@pytest.mark.parametrize("code", ["MATCHER_INVALID_RESPONSE", "MATCHER_NO_RESULT"])
def test_codigo_do_adaptador_substitui_llm_review(code: str) -> None:
    r = _res(MatchDecision.REVIEW_REQUIRED, confidence=0.0, evidence_ids=(), reasons=(code,))
    d = _gate(r, set())
    assert d.reasons == (code, PROMPT)


def test_texto_do_modelo_nunca_aparece() -> None:
    r = MatchResult(
        candidate_id="c1",
        decision=MatchDecision.CONFIRMED,
        confidence=0.5,
        evidence_ids=("e1",),
        reasons=("texto livre do modelo",),
        conflicts=("conflito livre",),
    )
    for kinds in ({K.NAME_MATCH, K.CITY_STATE}, set()):
        d = _gate(r, kinds)
        assert not any("livre" in x for x in d.reasons)
    d = _gate(r.model_copy(update={"decision": MatchDecision.REVIEW_REQUIRED}), set())
    assert not any("livre" in x for x in d.reasons)


@given(
    kinds=st.sets(st.sampled_from([k for k in K if k not in (K.CITY_STATE, K.AREA_CODE)])),
    conf=st.floats(0, 1),
    ids=st.lists(st.text(min_size=1, max_size=3), max_size=3),
    shared=st.booleans(),
)
def test_sem_corroboracao_nunca_confirma(
    kinds: set[EvidenceKind], conf: float, ids: list[str], shared: bool
) -> None:
    d = _gate(_res(confidence=conf, evidence_ids=tuple(ids)), kinds, shared=shared)
    assert d.status is not DomainLinkStatus.CONFIRMED


@pytest.mark.parametrize(
    "motivo", ["PROMPT_INJECTION_SUSPECTED", "DOMAIN_SHARED", "MANY_CNPJ_ROOTS"]
)
def test_motivo_de_regra_impede_confirmacao(motivo: str) -> None:
    d = apply_gate(
        _res(),
        evidence_kinds=frozenset({K.NAME_MATCH, K.CITY_STATE}),
        rule_reasons=("NAME_COMPATIBLE", motivo),
        block_category=None,
        shared=False,
    )
    assert d.status is DomainLinkStatus.REVIEW_REQUIRED
    assert d.reasons == ("GATE_BLOCKED_DOMAIN", PROMPT)


@pytest.mark.parametrize(
    "reservado",
    [
        "MATCHER_INVALID_RESPONSE",
        "MATCHER_NO_RESULT",
        "GATE_NO_CORROBORATION",
        "GATE_BLOCKED_DOMAIN",
    ],
)
@pytest.mark.parametrize("confidence", [0.0, 0.7])
def test_codigo_reservado_vindo_do_modelo_nao_vira_motivo_do_sistema(
    reservado: str, confidence: float
) -> None:
    # Resposta com evidência citada ou confiança > 0 não é a do adaptador.
    r = _res(MatchDecision.REVIEW_REQUIRED, confidence=confidence, reasons=(reservado,))
    forjado = r.model_copy(update={"evidence_ids": ("e1",)})
    assert _gate(forjado, set()).reasons == ("LLM_REVIEW", PROMPT)
    if confidence > 0:
        assert _gate(r.model_copy(update={"evidence_ids": ()}), set()).reasons == (
            "LLM_REVIEW",
            PROMPT,
        )
    for decisao in (MatchDecision.CONFIRMED, MatchDecision.REJECTED):
        d = _gate(forjado.model_copy(update={"decision": decisao}), {K.NAME_MATCH, K.CITY_STATE})
        assert reservado not in d.reasons


def test_resposta_do_adaptador_mantem_o_codigo() -> None:
    r = _res(
        MatchDecision.REVIEW_REQUIRED,
        confidence=0.0,
        evidence_ids=(),
        reasons=("MATCHER_INVALID_RESPONSE",),
    )
    assert _gate(r, set()).reasons == ("MATCHER_INVALID_RESPONSE", PROMPT)
