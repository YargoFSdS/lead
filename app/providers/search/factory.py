"""Fábrica do SearchProvider (stub da Fase 0; T3 substitui). Spec 00, §5.9."""

from app.core.settings import Settings
from app.domain.ports import SearchProvider


def build_search_provider(settings: Settings) -> SearchProvider:
    raise NotImplementedError("T3: build_search_provider")
