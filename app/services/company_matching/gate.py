"""Portão determinístico do matcher (spec 03, R46). Função pura."""

from dataclasses import dataclass

from app.domain.enums import DomainLinkStatus, EvidenceKind, MatchDecision
from app.domain.models import MatchResult
from app.services.company_matching.prompt import PROMPT_VERSION
from app.services.domain_discovery.blocklist import BlockCategory

_ADAPTER_CODES = frozenset({"MATCHER_INVALID_RESPONSE", "MATCHER_NO_RESULT"})


@dataclass(frozen=True, slots=True)
class GateDecision:
    status: DomainLinkStatus
    reasons: tuple[str, ...]


def apply_gate(
    result: MatchResult,
    *,
    evidence_kinds: frozenset[EvidenceKind],
    rule_reasons: tuple[str, ...],
    block_category: BlockCategory | None,
    shared: bool,
) -> GateDecision:
    """Traduz a decisão do modelo em status de vínculo (R46, R47).

    `rule_reasons` não entra na decisão: a spec não define uso para ele.
    """
    del rule_reasons
    prompt = f"LLM_PROMPT:{PROMPT_VERSION}"
    if result.decision is MatchDecision.REJECTED:
        return GateDecision(DomainLinkStatus.REJECTED, ("LLM_REJECTED", prompt))
    if result.decision is MatchDecision.REVIEW_REQUIRED:
        code = next((r for r in result.reasons if r in _ADAPTER_CODES), "LLM_REVIEW")
        return GateDecision(DomainLinkStatus.REVIEW_REQUIRED, (code, prompt))

    corroboration = tuple(
        f"CORROBORATION:{kind.value}"
        for kind in (EvidenceKind.CITY_STATE, EvidenceKind.AREA_CODE)
        if kind in evidence_kinds
    )
    failure: str | None = None
    if not corroboration:
        failure = "GATE_NO_CORROBORATION"
    elif EvidenceKind.NAME_MATCH not in evidence_kinds:
        failure = "GATE_NO_NAME_EVIDENCE"
    elif EvidenceKind.CNPJ_OTHER_ROOT in evidence_kinds:
        failure = "GATE_CNPJ_CONFLICT"
    elif block_category is not None or shared:
        failure = "GATE_BLOCKED_DOMAIN"
    elif not result.evidence_ids:
        failure = "GATE_NO_EVIDENCE_CITED"
    if failure is not None:
        return GateDecision(DomainLinkStatus.REVIEW_REQUIRED, (failure, prompt))
    return GateDecision(DomainLinkStatus.CONFIRMED, ("LLM_CONFIRMED", prompt, *corroboration))
