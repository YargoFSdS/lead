"""Configuração da aplicação (spec 00, §5.1.1). Segredos são `SecretStr`."""

from __future__ import annotations

import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import (
    Field,
    PositiveInt,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.errors import ConfigError

DEV_PEPPER = "dev-only-pepper-not-for-production"
MIN_PEPPER_BYTES = 32
MIN_API_KEY_CHARS = 32
_CODE_RE = re.compile(r"CONFIG_[A-Z_]+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_name: str = "lead-intelligence-br"
    database_url: str = "postgresql+asyncpg://app:localdev@postgres:5432/leads"
    test_database_url: str = "postgresql+asyncpg://app:localdev@localhost:54321/leads_test"
    api_key: SecretStr = SecretStr("")
    suppression_pepper: SecretStr = SecretStr("")

    search_provider: Literal["fake", "brave"] = "fake"
    brave_api_key: SecretStr = SecretStr("")
    llm_provider: Literal["fake", "openai", "ollama"] = "fake"
    llm_model: str = ""
    openai_api_key: SecretStr = SecretStr("")
    email_verifier_provider: Literal["fake", "millionverifier"] = "fake"
    millionverifier_api_key: SecretStr = SecretStr("")

    allow_paid_providers: bool = False
    job_default_budget_usd: Decimal = Field(default=Decimal("10.00"), ge=0, allow_inf_nan=False)
    max_concurrent_jobs: PositiveInt = 2
    max_company_concurrency: PositiveInt = 10
    max_searches_per_company: PositiveInt = 1
    max_heuristic_candidates: PositiveInt = 6
    max_pages_per_domain: PositiveInt = 5
    crawl_timeout_seconds: float = Field(default=15.0, gt=0, allow_inf_nan=False)
    crawl_max_response_bytes: PositiveInt = 2_097_152
    crawler_user_agent: str = ""
    shared_domain_root_threshold: PositiveInt = 5
    domain_ttl_days: PositiveInt = 90
    email_check_ttl_days: PositiveInt = 90
    search_retry_days: PositiveInt = 180
    registry_snapshot_dir: Path = Path("/data/rfb")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("crawler_user_agent")
    @classmethod
    def _no_control_chars(cls, value: str) -> str:
        if _CONTROL_RE.search(value):
            raise ValueError("CONFIG_INVALID_VALUE: CRAWLER_USER_AGENT com caractere de controle")
        return value

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        pares = (
            (self.search_provider, self.brave_api_key),
            (self.llm_provider, self.openai_api_key),
            (self.email_verifier_provider, self.millionverifier_api_key),
        )
        for provedor, chave in pares:
            # ollama é local e gratuito: sem chave e sem allow_paid_providers (spec 03, R54a).
            if provedor not in ("fake", "ollama") and (
                not self.allow_paid_providers or not chave.get_secret_value()
            ):
                raise ValueError(
                    "CONFIG_PAID_PROVIDER_NOT_ALLOWED: provedor real exige chave "
                    "e ALLOW_PAID_PROVIDERS=true"
                )
        if self.llm_provider in ("openai", "ollama") and self.llm_model == "":
            raise ValueError(
                "CONFIG_LLM_MODEL_REQUIRED: LLM_MODEL é obrigatório com openai e ollama"
            )
        if self.app_env == "production":
            pepper = self.suppression_pepper.get_secret_value().strip()
            if not (
                self.api_key.get_secret_value().strip()
                and pepper
                and self.crawler_user_agent.strip()
            ):
                raise ValueError(
                    "CONFIG_MISSING_SECRET: produção exige API_KEY, SUPPRESSION_PEPPER "
                    "e CRAWLER_USER_AGENT"
                )
            if len(pepper.encode("utf-8")) < MIN_PEPPER_BYTES or pepper == DEV_PEPPER:
                raise ValueError(
                    "CONFIG_WEAK_SECRET: SUPPRESSION_PEPPER precisa ter ao menos "
                    f"{MIN_PEPPER_BYTES} bytes e não pode ser o valor de desenvolvimento"
                )
            if len(self.api_key.get_secret_value().strip()) < MIN_API_KEY_CHARS:
                raise ValueError(
                    "CONFIG_WEAK_SECRET: API_KEY precisa ter ao menos "
                    f"{MIN_API_KEY_CHARS} caracteres"
                )
        return self

    @property
    def pepper(self) -> bytes:
        valor = self.suppression_pepper.get_secret_value()
        return (valor or DEV_PEPPER).encode("utf-8")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        codes = [
            m.group(0) if (m := _CODE_RE.search(str(e["msg"]))) else "CONFIG_INVALID_VALUE"
            for e in exc.errors(include_input=False, include_url=False, include_context=False)
        ]
        unique = list(dict.fromkeys(codes))
        raise ConfigError(", ".join(unique), error_code=unique[0]) from None
