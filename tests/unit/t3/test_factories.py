"""Fábricas e handlers reais da T3 (R54; T3-49)."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr

from app.core.errors import ConfigError
from app.core.settings import Settings
from app.domain.enums import Step
from app.providers.llm.factory import build_company_matcher
from app.providers.search.brave import BraveSearchProvider
from app.providers.search.factory import build_search_provider
from app.services.company_matching.llm_matcher import LlmCompanyMatcher
from app.services.domain_discovery import free_handler, paid_handler

ROOT = Path(__file__).resolve().parents[3]
CHAVE = "sentinela-chave-secreta-123"


def _settings(**campos: Any) -> Settings:
    settings = Settings(_env_file=None)
    for nome, valor in campos.items():
        setattr(settings, nome, valor)
    return settings


def test_brave_devolve_adaptador_real_sem_vazar_a_chave() -> None:
    provider = build_search_provider(
        _settings(search_provider="brave", brave_api_key=SecretStr(CHAVE))
    )
    assert isinstance(provider, BraveSearchProvider)
    assert provider.name == "brave"
    assert CHAVE not in repr(provider)


def test_openai_devolve_matcher_real_sem_vazar_a_chave() -> None:
    matcher = build_company_matcher(
        _settings(llm_provider="openai", llm_model="modelo-x", openai_api_key=SecretStr(CHAVE))
    )
    assert isinstance(matcher, LlmCompanyMatcher)
    assert matcher.name == "openai"
    assert CHAVE not in repr(matcher)


def test_ollama_devolve_matcher_real_sem_chave() -> None:
    matcher = build_company_matcher(_settings(llm_provider="ollama", llm_model="qwen2.5:7b"))
    assert isinstance(matcher, LlmCompanyMatcher)
    assert matcher.name == "ollama"


@pytest.mark.parametrize("valor", ["fake", "desconhecido"])
def test_busca_nao_suportada(valor: str) -> None:
    with pytest.raises(ConfigError) as info:
        build_search_provider(_settings(search_provider=valor))
    assert info.value.code == "SEARCH_PROVIDER_UNSUPPORTED"


@pytest.mark.parametrize("valor", ["fake", "desconhecido"])
def test_matcher_nao_suportado(valor: str) -> None:
    with pytest.raises(ConfigError) as info:
        build_company_matcher(_settings(llm_provider=valor))
    assert info.value.code == "MATCHER_PROVIDER_UNSUPPORTED"


def test_build_handler_devolve_handlers_reais_com_blocklist() -> None:
    from app.services.domain_discovery.blocklist import Blocklist
    from app.services.domain_discovery.free_handler import DomainFreeHandler
    from app.services.domain_discovery.paid_handler import DomainPaidHandler

    livre = free_handler.build_handler(None)  # type: ignore[arg-type]
    pago = paid_handler.build_handler(None)  # type: ignore[arg-type]
    assert isinstance(livre, DomainFreeHandler)
    assert isinstance(pago, DomainPaidHandler)
    assert livre.step is Step.DOMAIN_FREE
    assert pago.step is Step.DOMAIN_PAID
    assert isinstance(livre._blocklist, Blocklist)
    assert isinstance(pago._blocklist, Blocklist)
    assert livre._blocklist.category_of("facebook.com") is not None


def test_nenhum_modulo_da_trilha_importa_o_stub() -> None:
    pastas = [
        "app/services/domain_discovery",
        "app/services/company_matching",
        "app/providers/search",
        "app/providers/llm",
    ]
    for pasta in pastas:
        for arquivo in (ROOT / pasta).rglob("*.py"):
            assert "_stub" not in arquivo.read_text(), arquivo
