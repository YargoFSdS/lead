"""Tabela de decisão (spec 03, §6.4, R19–R29, R55). Funções puras."""

from dataclasses import dataclass

from app.domain.enums import DomainLinkStatus, DomainSource
from app.services.domain_discovery.blocklist import BlockCategory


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
    raise NotImplementedError("T3: decide")


def overrides_llm_confirmation(decision: RuleDecision) -> bool:
    raise NotImplementedError("T3: overrides_llm_confirmation")
