"""Score do contato (stub da Fase 0; T5 substitui). Spec 00, §5.9."""

from app.domain.models import ContactScoreInput
from app.services.scoring.model import ContactScore


def score_contact(data: ContactScoreInput) -> int:
    raise NotImplementedError("T5: score_contact")


def score_breakdown(data: ContactScoreInput) -> ContactScore:
    raise NotImplementedError("T5: score_breakdown")
