"""Dossiê enviado ao matcher (spec 03, R41, R42)."""

from collections.abc import Sequence

from app.domain.models import CandidateDossier, CompanyIdentity
from app.repositories.models import CompanyRow
from app.services.domain_discovery.views import EvidenceView, LinkView


def detect_injection(excerpt: str) -> bool:
    raise NotImplementedError("T3: detect_injection")


def build_identity(company: CompanyRow) -> CompanyIdentity:
    raise NotImplementedError("T3: build_identity")


def build_dossiers(
    links: Sequence[tuple[LinkView, Sequence[EvidenceView]]],
) -> list[CandidateDossier]:
    raise NotImplementedError("T3: build_dossiers")
