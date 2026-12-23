"""Prompt versionado do matcher (spec 03, R43)."""

from collections.abc import Sequence

from app.domain.models import CandidateDossier, CompanyIdentity

PROMPT_VERSION = "matcher-v1"
PROMPTS: dict[str, str] = {}  # texto na T3-3x
PROMPT_SHA256: dict[str, str] = {}


def build_user_message(company: CompanyIdentity, candidates: Sequence[CandidateDossier]) -> str:
    raise NotImplementedError("T3: build_user_message")
