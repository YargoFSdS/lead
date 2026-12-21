"""Configuração da aplicação (spec 00, §5.1.1). Segredos são `SecretStr`."""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveInt, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_PEPPER = "dev-only-pepper-not-for-production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "lead-intelligence-br"
    database_url: str = "postgresql+asyncpg://app:localdev@postgres:5432/leads"
    test_database_url: str = "postgresql+asyncpg://app:localdev@localhost:54321/leads_test"
    api_key: SecretStr = SecretStr("")
    suppression_pepper: SecretStr = SecretStr("")

    search_provider: Literal["fake", "brave"] = "fake"
    brave_api_key: SecretStr = SecretStr("")
    llm_provider: Literal["fake", "openai"] = "fake"
    llm_model: str = ""
    openai_api_key: SecretStr = SecretStr("")
    email_verifier_provider: Literal["fake", "millionverifier"] = "fake"
    millionverifier_api_key: SecretStr = SecretStr("")

    allow_paid_providers: bool = False
    job_default_budget_usd: Decimal = Field(default=Decimal("10.00"), ge=0)
    max_concurrent_jobs: PositiveInt = 2
    max_company_concurrency: PositiveInt = 10
    max_searches_per_company: PositiveInt = 1
    max_heuristic_candidates: PositiveInt = 6
    max_pages_per_domain: PositiveInt = 5
    crawl_timeout_seconds: float = Field(default=15.0, gt=0)
    crawl_max_response_bytes: PositiveInt = 2_097_152
    crawler_user_agent: str = ""
    shared_domain_root_threshold: PositiveInt = 5
    domain_ttl_days: PositiveInt = 90
    email_check_ttl_days: PositiveInt = 90
    search_retry_days: PositiveInt = 180
    registry_snapshot_dir: Path = Path("/data/rfb")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        pares = (
            (self.search_provider, self.brave_api_key),
            (self.llm_provider, self.openai_api_key),
            (self.email_verifier_provider, self.millionverifier_api_key),
        )
        for provedor, chave in pares:
            if provedor != "fake" and (
                not self.allow_paid_providers or not chave.get_secret_value()
            ):
                raise ValueError(
                    "CONFIG_PAID_PROVIDER_NOT_ALLOWED: provedor real exige chave "
                    "e ALLOW_PAID_PROVIDERS=true"
                )
        if self.llm_provider == "openai" and self.llm_model == "":
            raise ValueError("CONFIG_LLM_MODEL_REQUIRED: LLM_MODEL é obrigatório com openai")
        if self.app_env == "production" and not (
            self.api_key.get_secret_value()
            and self.suppression_pepper.get_secret_value()
            and self.crawler_user_agent
        ):
            raise ValueError(
                "CONFIG_MISSING_SECRET: produção exige API_KEY, SUPPRESSION_PEPPER "
                "e CRAWLER_USER_AGENT"
            )
        return self

    @property
    def pepper(self) -> bytes:
        valor = self.suppression_pepper.get_secret_value()
        return (valor or DEV_PEPPER).encode("utf-8")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
