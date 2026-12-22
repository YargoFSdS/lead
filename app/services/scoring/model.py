"""Tipos de saída do score de contato (T5). Spec 05, §5."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

SCORE_VERSION: Final = "score-v1"


class ZeroReason(StrEnum):
    SUPPRESSED = "SUPPRESSED"
    NO_ORIGIN = "NO_ORIGIN"


class ScoreCap(StrEnum):
    INVALID_CHECK = "INVALID_CHECK"


@dataclass(frozen=True, slots=True)
class ContactScore:
    total: int  # 0 a 100
    identity: int  # 0 a 30
    publication: int  # 0 a 30; pontua pela origem do contato (R14)
    deliverability: int  # 0 a 25
    department: int  # 0 a 15
    zero_reason: ZeroReason | None
    cap: ScoreCap | None
    version: str  # SCORE_VERSION
