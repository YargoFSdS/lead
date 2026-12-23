"""Validação da saída do matcher (spec 03, R44, R45)."""

import math
from collections.abc import Sequence

from app.domain.enums import MatchDecision
from app.domain.models import CandidateDossier, MatchResult
from app.services.company_matching.schema import MatcherItem, MatcherOutput

MAX_TEXT_ITEMS = 5


def _item_valid(item: MatcherItem, allowed_evidence: frozenset[str]) -> bool:
    if math.isnan(item.confidence) or not 0.0 <= item.confidence <= 1.0:
        return False
    if len(item.reasons) > MAX_TEXT_ITEMS or len(item.conflicts) > MAX_TEXT_ITEMS:
        return False
    return all(e in allowed_evidence for e in item.evidence_ids)


def validate_output(
    output: MatcherOutput, dossiers: Sequence[CandidateDossier]
) -> list[MatchResult] | None:
    """None = resposta inválida."""
    evidence_by_candidate = {d.candidate_id: frozenset(e.id for e in d.evidence) for d in dossiers}
    items: dict[str, MatcherItem] = {}
    for item in output.results:
        allowed = evidence_by_candidate.get(item.candidate_id)
        if allowed is None or item.candidate_id in items or not _item_valid(item, allowed):
            return None
        items[item.candidate_id] = item

    results: list[MatchResult] = []
    for dossier in dossiers:
        found = items.get(dossier.candidate_id)
        if found is None:
            results.append(
                MatchResult(
                    candidate_id=dossier.candidate_id,
                    decision=MatchDecision.REVIEW_REQUIRED,
                    confidence=0.0,
                    reasons=("MATCHER_NO_RESULT",),
                )
            )
            continue
        results.append(
            MatchResult(
                candidate_id=found.candidate_id,
                decision=MatchDecision(found.decision),
                confidence=found.confidence,
                evidence_ids=tuple(found.evidence_ids),
                reasons=tuple(found.reasons),
                conflicts=tuple(found.conflicts),
            )
        )
    return results
