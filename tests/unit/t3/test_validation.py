"""T3-31: validação da resposta do matcher (R44, R45)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.domain.enums import (
    DomainLinkKind,
    DomainSource,
    EvidenceKind,
    EvidenceSourceType,
    MatchDecision,
)
from app.domain.models import CandidateDossier, Evidence
from app.services.company_matching.schema import MatcherItem, MatcherOutput
from app.services.company_matching.validation import validate_output
from tests.fixtures.t3.replay_llm import ReplayLlmClient

LLM_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "t3" / "llm"
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def _ev(ev_id: str) -> Evidence:
    return Evidence(
        id=ev_id,
        kind=EvidenceKind.NAME_MATCH,
        source_type=next(iter(EvidenceSourceType)),
        source_url="https://x.example/",
        excerpt="Empresa Exemplo",
        captured_at=NOW,
    )


def _dossier(cid: str, *ev_ids: str) -> CandidateDossier:
    return CandidateDossier(
        candidate_id=cid,
        fqdn=f"{cid}.example",
        registrable_domain=f"{cid}.example",
        kind=DomainLinkKind.WEBSITE,
        source=DomainSource.HEURISTIC,
        evidence=tuple(_ev(e) for e in ev_ids),
    )


def _item(cid: str = "dom_001", evidence_ids: list[str] | None = None, **kw: object) -> MatcherItem:
    base: dict[str, object] = {
        "candidate_id": cid,
        "decision": "REVIEW_REQUIRED",
        "confidence": 0.5,
        "evidence_ids": ["ev_001"] if evidence_ids is None else evidence_ids,
        "reasons": [],
        "conflicts": [],
    }
    base.update(kw)
    return MatcherItem.model_validate(base)


DOSSIERS = [_dossier("dom_001", "ev_001", "ev_002")]


async def _parsed(nome: str) -> MatcherOutput:
    client = ReplayLlmClient.from_file(LLM_DIR / f"{nome}.json")
    c = await client.complete_structured(
        system="s", user="u", schema=MatcherOutput, model="m", max_output_tokens=600
    )
    assert isinstance(c.parsed, MatcherOutput)
    return c.parsed


@pytest.mark.parametrize(
    "nome",
    ["confirmed_valido", "confirmed_sem_corroboracao", "confirmed_manipulado", "review_valido"],
)
async def test_fixtures_validas(nome: str) -> None:
    out = validate_output(await _parsed(nome), DOSSIERS)

    assert out is not None
    assert [r.candidate_id for r in out] == ["dom_001"]


async def test_rejected_valido_mapeia_decisao() -> None:
    out = validate_output(await _parsed("rejected_valido"), DOSSIERS)

    assert out is not None
    assert out[0].decision is MatchDecision.REJECTED


@pytest.mark.parametrize(
    "nome", ["confianca_fora_da_faixa", "evidence_id_inexistente", "candidate_id_desconhecido"]
)
async def test_fixtures_invalidas(nome: str) -> None:
    assert validate_output(await _parsed(nome), DOSSIERS) is None


def test_resultado_duplicado_invalida() -> None:
    out = MatcherOutput(results=[_item(), _item()])

    assert validate_output(out, DOSSIERS) is None


def test_evidence_id_de_outro_candidato_invalida() -> None:
    dossiers = [_dossier("dom_001", "ev_001"), _dossier("dom_002", "ev_002")]
    out = MatcherOutput(results=[_item("dom_001", ["ev_002"])])

    assert validate_output(out, dossiers) is None


def test_candidato_ausente_vira_no_result_so_para_ele_na_ordem_recebida() -> None:
    dossiers = [_dossier("dom_001", "ev_001"), _dossier("dom_002", "ev_002")]
    out = MatcherOutput(results=[_item("dom_002", ["ev_002"])])

    res = validate_output(out, dossiers)

    assert res is not None
    assert [r.candidate_id for r in res] == ["dom_001", "dom_002"]
    assert res[0].decision is MatchDecision.REVIEW_REQUIRED
    assert res[0].confidence == 0.0
    assert res[0].reasons == ("MATCHER_NO_RESULT",)
    assert res[1].reasons == ()


def test_resposta_vazia_vira_no_result_para_todos() -> None:
    res = validate_output(MatcherOutput(results=[]), DOSSIERS)

    assert res is not None
    assert res[0].reasons == ("MATCHER_NO_RESULT",)


@pytest.mark.parametrize("campo", ["reasons", "conflicts"])
def test_seis_itens_invalida_e_cinco_vale(campo: str) -> None:
    ok = MatcherOutput(results=[_item(**{campo: ["a"] * 5})])
    ruim = MatcherOutput(results=[_item(**{campo: ["a"] * 6})])

    assert validate_output(ok, DOSSIERS) is not None
    assert validate_output(ruim, DOSSIERS) is None


@pytest.mark.parametrize("conf", [-0.01, 1.01, float("nan")])
def test_confianca_fora_da_faixa_invalida(conf: float) -> None:
    assert validate_output(MatcherOutput(results=[_item(confidence=conf)]), DOSSIERS) is None


@pytest.mark.parametrize("conf", [0.0, 1.0])
def test_confianca_nos_limites_vale(conf: float) -> None:
    assert validate_output(MatcherOutput(results=[_item(confidence=conf)]), DOSSIERS) is not None


def test_evidence_ids_e_textos_sao_repassados() -> None:
    item = _item(
        decision="CONFIRMED",
        confidence=0.9,
        evidence_ids=["ev_001", "ev_002"],
        reasons=["x"],
        conflicts=["y"],
    )

    res = validate_output(MatcherOutput(results=[item]), DOSSIERS)

    assert res is not None
    assert res[0].decision is MatchDecision.CONFIRMED
    assert res[0].evidence_ids == ("ev_001", "ev_002")
    assert res[0].reasons == ("x",)
    assert res[0].conflicts == ("y",)
