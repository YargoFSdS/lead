"""Portão determinístico do matcher (spec 03, R46). Função pura."""

from dataclasses import dataclass

from app.domain.enums import DomainLinkStatus, EvidenceKind, MatchDecision
from app.domain.models import MatchResult
from app.services.company_matching.prompt import PROMPT_VERSION
from app.services.domain_discovery.blocklist import BlockCategory

_ADAPTER_CODES = frozenset({"MATCHER_INVALID_RESPONSE", "MATCHER_NO_RESULT"})
_BLOCKING_RULE_REASONS = frozenset(
    {"PROMPT_INJECTION_SUSPECTED", "DOMAIN_SHARED", "MANY_CNPJ_ROOTS"}
)


def adapter_code(result: MatchResult) -> str | None:
    """Código do adaptador só se a resposta tem a forma exata que ele produz (R47).

    O adaptador devolve confiança 0, sem evidência citada nem conflitos e com um único
    motivo. Um texto do modelo igual ao código, em resposta com outra forma, não conta.
    """
    if (
        len(result.reasons) == 1
        and result.reasons[0] in _ADAPTER_CODES
        and result.confidence == 0.0
        and not result.evidence_ids
        and not result.conflicts
    ):
        return result.reasons[0]
    return None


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

    `rule_reasons` só impede confirmação (defesa em profundidade): motivo de regra de injeção,
    domínio compartilhado ou muitas raízes rebaixa com `GATE_BLOCKED_DOMAIN`.
    """
    prompt = f"LLM_PROMPT:{PROMPT_VERSION}"
    if result.decision is MatchDecision.REJECTED:
        return GateDecision(DomainLinkStatus.REJECTED, ("LLM_REJECTED", prompt))
    if result.decision is MatchDecision.REVIEW_REQUIRED:
        code = adapter_code(result) or "LLM_REVIEW"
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
    elif block_category is not None or shared or _BLOCKING_RULE_REASONS & set(rule_reasons):
        failure = "GATE_BLOCKED_DOMAIN"
    elif not result.evidence_ids:
        failure = "GATE_NO_EVIDENCE_CITED"
    if failure is not None:
        return GateDecision(DomainLinkStatus.REVIEW_REQUIRED, (failure, prompt))
    return GateDecision(DomainLinkStatus.CONFIRMED, ("LLM_CONFIRMED", prompt, *corroboration))
