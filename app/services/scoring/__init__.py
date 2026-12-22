"""Score do contato (T5): contrato público do pacote."""

from app.services.scoring.model import SCORE_VERSION, ContactScore, ScoreCap, ZeroReason
from app.services.scoring.score import score_breakdown, score_contact

__all__ = [
    "SCORE_VERSION",
    "ContactScore",
    "ScoreCap",
    "ZeroReason",
    "score_breakdown",
    "score_contact",
]
