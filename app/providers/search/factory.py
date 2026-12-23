"""Fábrica do SearchProvider (spec 03, R54; spec 00 §5.9).

Só constrói adaptador real. Não confere chave nem permissão: isso é do validador de `Settings`.
"""

from app.core.errors import ConfigError
from app.core.settings import Settings
from app.domain.ports import SearchProvider
from app.providers.search.brave import BraveSearchProvider


def build_search_provider(settings: Settings) -> SearchProvider:
    if settings.search_provider == "brave":
        return BraveSearchProvider(settings.brave_api_key.get_secret_value())
    raise ConfigError("", error_code="SEARCH_PROVIDER_UNSUPPORTED")
