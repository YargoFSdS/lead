"""Portão determinístico do matcher (spec 03, R46). Função pura."""

from dataclasses import dataclass

from app.domain.enums import DomainLinkStatus, EvidenceKind
from app.domain.models import MatchResult
from app.services.domain_discovery.blocklist import BlockCategory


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
    raise NotImplementedError("T3: apply_gate")
