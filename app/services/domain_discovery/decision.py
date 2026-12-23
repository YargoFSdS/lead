"""Tabela de decisão (spec 03, §6.4, R19–R29, R55). Funções puras."""

from dataclasses import dataclass

from app.domain.enums import DomainLinkStatus, DomainSource
from app.services.domain_discovery.blocklist import BlockCategory
from app.services.domain_discovery.constants import (
    MAX_DISTINCT_ROOTS_ON_SITE,
    NAME_MATCH_THRESHOLD,
    STRONG_SOURCES,
)


@dataclass(frozen=True, slots=True)
class EvidenceSummary:
    readable: bool
    cnpj_exact: bool
    cnpj_same_root: bool
    cnpj_other_root: bool
    distinct_cnpj_roots: int
    name_score: float | None  # None: nome genérico demais ou não encontrado
    name_too_generic: bool = False


@dataclass(frozen=True, slots=True)
class RuleDecision:
    status: DomainLinkStatus
    inherited: bool
    confidence: float
    reasons: tuple[str, ...]


def decide(
    summary: EvidenceSummary,
    source: DomainSource,
    *,
    block_category: BlockCategory | None,
    shared: bool,
) -> RuleDecision:
    if block_category is not None:
        return RuleDecision(
            DomainLinkStatus.REJECTED, False, 0.0, (f"BLOCKLISTED:{block_category.value}",)
        )
    if not summary.readable:
        return RuleDecision(DomainLinkStatus.CANDIDATE, False, 0.0, ("NO_READABLE_PAGE",))

    decision = _base_decision(summary, source)
    if decision.status is not DomainLinkStatus.CONFIRMED:
        return decision
    return _apply_ceilings(decision, summary, shared=shared)


def _base_decision(summary: EvidenceSummary, source: DomainSource) -> RuleDecision:
    if summary.cnpj_exact:
        return RuleDecision(DomainLinkStatus.CONFIRMED, False, 0.99, ("CNPJ_EXACT",))
    if summary.cnpj_same_root:
        return RuleDecision(DomainLinkStatus.CONFIRMED, True, 0.95, ("CNPJ_SAME_ROOT",))
    if summary.cnpj_other_root:
        return RuleDecision(DomainLinkStatus.REJECTED, False, 0.0, ("CNPJ_OTHER_ROOT",))
    score = summary.name_score
    if score is not None and score >= NAME_MATCH_THRESHOLD:
        nome = f"NAME_SCORE:{score:.2f}"
        if source in STRONG_SOURCES:
            return RuleDecision(
                DomainLinkStatus.CONFIRMED, False, 0.85, ("NAME_COMPATIBLE", "STRONG_ORIGIN", nome)
            )
        return RuleDecision(
            DomainLinkStatus.REVIEW_REQUIRED, False, 0.50, ("NAME_COMPATIBLE", "WEAK_ORIGIN", nome)
        )
    if summary.name_too_generic:
        return RuleDecision(DomainLinkStatus.REJECTED, False, 0.0, ("NAME_TOO_GENERIC",))
    return RuleDecision(DomainLinkStatus.REJECTED, False, 0.0, ("NO_COMPATIBLE_EVIDENCE",))


def _apply_ceilings(
    decision: RuleDecision, summary: EvidenceSummary, *, shared: bool
) -> RuleDecision:
    reasons = decision.reasons
    rebaixar = False
    if summary.distinct_cnpj_roots > MAX_DISTINCT_ROOTS_ON_SITE:
        reasons = (*reasons, "MANY_CNPJ_ROOTS")
        rebaixar = True
    if shared:
        reasons = (*reasons, "DOMAIN_SHARED")
        rebaixar = True
    if not rebaixar:
        return decision
    return RuleDecision(
        DomainLinkStatus.REVIEW_REQUIRED, decision.inherited, decision.confidence, reasons
    )


_MOTIVOS_QUE_LIBERAM_LLM = frozenset({"REDIRECT_BLOCKLISTED", "CNPJ_OTHER_ROOT"})
_TETOS_QUE_LIBERAM_LLM = frozenset({"MANY_CNPJ_ROOTS", "DOMAIN_SHARED"})


def overrides_llm_confirmation(decision: RuleDecision) -> bool:
    """R55: a regra só rebaixa confirmação do LLM com fato novo (tabela da seção 6.4)."""
    if decision.status is DomainLinkStatus.CONFIRMED:
        return True
    if decision.status is DomainLinkStatus.REJECTED:
        return any(
            motivo.startswith("BLOCKLISTED:") or motivo in _MOTIVOS_QUE_LIBERAM_LLM
            for motivo in decision.reasons
        )
    if decision.status is DomainLinkStatus.REVIEW_REQUIRED:
        return any(motivo in _TETOS_QUE_LIBERAM_LLM for motivo in decision.reasons)
    return False
