"""Fábrica do CompanyMatcher (spec 03, R54; spec 00 §5.9).

Só constrói adaptador real. Não confere chave nem modelo: isso é do validador de `Settings`.
"""

from app.core.errors import ConfigError
from app.core.settings import Settings
from app.domain.ports import CompanyMatcher
from app.providers.llm.ollama_client import OllamaStructuredClient
from app.providers.llm.openai_client import OpenAIStructuredClient
from app.services.company_matching.llm_matcher import LlmCompanyMatcher


def build_company_matcher(settings: Settings) -> CompanyMatcher:
    if settings.llm_provider == "openai":
        client = OpenAIStructuredClient(settings.openai_api_key.get_secret_value())
        return LlmCompanyMatcher(client, model=settings.llm_model)
    if settings.llm_provider == "ollama":
        return LlmCompanyMatcher(OllamaStructuredClient(), model=settings.llm_model)
    raise ConfigError("", error_code="MATCHER_PROVIDER_UNSUPPORTED")
