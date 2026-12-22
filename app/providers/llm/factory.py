"""Fábrica do CompanyMatcher (stub da Fase 0; T3 substitui). Spec 00, §5.9."""

from app.core.settings import Settings
from app.domain.ports import CompanyMatcher


def build_company_matcher(settings: Settings) -> CompanyMatcher:
    raise NotImplementedError("T3: build_company_matcher")
