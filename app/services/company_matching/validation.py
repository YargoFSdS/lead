"""Validação da saída do matcher (spec 03, R44, R45)."""

from collections.abc import Sequence

from app.domain.models import CandidateDossier, MatchResult
from app.services.company_matching.schema import MatcherOutput


def validate_output(
    output: MatcherOutput, dossiers: Sequence[CandidateDossier]
) -> list[MatchResult] | None:
    """None = resposta inválida."""
    raise NotImplementedError("T3: validate_output")
