"""T3-33: LlmCompanyMatcher com ReplayLlmClient (R44, R45, R48, R50)."""

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest

from app.core.errors import ProviderTemporaryError
from app.core.usage import Charge, current_charge
from app.domain.enums import (
    DomainLinkKind,
    DomainSource,
    EvidenceKind,
    EvidenceSourceType,
    MatchDecision,
)
from app.domain.models import CandidateDossier, CompanyIdentity, Evidence
from app.providers.llm.base import LlmCompletion, LlmUsage
from app.services.company_matching.llm_matcher import LlmCompanyMatcher
from app.services.company_matching.prompt import PROMPT_VERSION, PROMPTS
from app.services.domain_discovery.constants import LLM_MAX_OUTPUT_TOKENS
from tests.fixtures.t3.replay_llm import ReplayLlmClient

LLM_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "t3" / "llm"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
COMPANY = CompanyIdentity(company_id=uuid4(), cnpj="11222333000181", cnpj_root="11222333")


def _dossier(cid: str, *ev_ids: str) -> CandidateDossier:
    return CandidateDossier(
        candidate_id=cid,
        fqdn=f"{cid}.example",
        registrable_domain=f"{cid}.example",
        kind=DomainLinkKind.WEBSITE,
        source=DomainSource.HEURISTIC,
        evidence=tuple(
            Evidence(
                id=e,
                kind=EvidenceKind.NAME_MATCH,
                source_type=next(iter(EvidenceSourceType)),
                source_url="https://x.example/",
                excerpt="Empresa Exemplo",
                captured_at=NOW,
            )
            for e in ev_ids
        ),
    )


def _matcher(fixture: str) -> tuple[LlmCompanyMatcher, ReplayLlmClient]:
    client = ReplayLlmClient.from_file(LLM_DIR / f"{fixture}.json")
    return LlmCompanyMatcher(client, model="m-test"), client


@pytest.fixture
def charge() -> Iterator[Charge]:
    c = Charge("openai", "match", 1, Decimal("0.01"))
    token = current_charge.set(c)
    yield c
    current_charge.reset(token)


async def test_name_and_valid_response(charge: Charge) -> None:
    matcher, client = _matcher("confirmed_valido")
    assert matcher.name == "openai"
    out = await matcher.match(COMPANY, [_dossier("dom_001", "ev_001", "ev_002")])
    assert [r.candidate_id for r in out] == ["dom_001"]
    assert out[0].decision is MatchDecision.CONFIRMED
    call = client.calls[0]
    assert call["max_output_tokens"] == LLM_MAX_OUTPUT_TOKENS
    assert call["system"] == PROMPTS[PROMPT_VERSION]
    assert call["model"] == "m-test"
    assert charge.actual_units == 1
    assert charge.metadata == {
        "model": "m-test",
        "prompt_version": PROMPT_VERSION,
        "input_tokens": 412,
        "output_tokens": 58,
    }


async def test_empty_candidates_no_call(charge: Charge) -> None:
    matcher, client = _matcher("confirmed_valido")
    assert await matcher.match(COMPANY, []) == []
    assert client.calls == []
    assert not charge.reported


@pytest.mark.parametrize(
    "fixture",
    [
        "json_quebrado",
        "recusa",
        "campo_extra",
        "evidence_id_inexistente",
        "candidate_id_desconhecido",
    ],
)
async def test_invalid_response_all_review(charge: Charge, fixture: str) -> None:
    matcher, _ = _matcher(fixture)
    dossiers = [_dossier("dom_001", "ev_001"), _dossier("dom_002", "ev_003")]
    out = await matcher.match(COMPANY, dossiers)
    assert [r.candidate_id for r in out] == ["dom_001", "dom_002"]
    for r in out:
        assert r.decision is MatchDecision.REVIEW_REQUIRED
        assert r.confidence == 0.0
        assert r.reasons == ("MATCHER_INVALID_RESPONSE",)
    assert charge.actual_units == 1
    assert set(charge.metadata) == {"model", "prompt_version", "input_tokens", "output_tokens"}


async def test_missing_candidate_gets_no_result() -> None:
    matcher, _ = _matcher("confirmed_valido")
    out = await matcher.match(
        COMPANY, [_dossier("dom_001", "ev_001", "ev_002"), _dossier("dom_002", "ev_003")]
    )
    assert out[1].candidate_id == "dom_002"
    assert out[1].reasons == ("MATCHER_NO_RESULT",)


async def test_provider_error_propagates_without_usage(charge: Charge) -> None:
    matcher, client = _matcher("confirmed_valido")
    client.fail_next(ProviderTemporaryError("x"))
    with pytest.raises(ProviderTemporaryError):
        await matcher.match(COMPANY, [_dossier("dom_001", "ev_001")])
    assert not charge.reported


async def test_missing_usage_reports_zero_tokens(charge: Charge) -> None:
    matcher, client = _matcher("confirmed_valido")

    async def fake(**_: object) -> LlmCompletion:
        return LlmCompletion(parsed=None, refused=True, usage=None, model="m")  # type: ignore[arg-type]

    client.complete_structured = fake  # type: ignore[method-assign]
    await matcher.match(COMPANY, [_dossier("dom_001")])
    assert charge.metadata["input_tokens"] == 0
    assert charge.metadata["output_tokens"] == 0
    assert LlmUsage(0, 0)
