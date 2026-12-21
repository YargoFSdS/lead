from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.settings import DEV_PEPPER, Settings

ROOT = Path(__file__).resolve().parents[3]
PAGOS = {
    "search_provider": ("brave", "brave_api_key"),
    "llm_provider": ("openai", "openai_api_key"),
    "email_verifier_provider": ("millionverifier", "millionverifier_api_key"),
}


def _env_example() -> dict[str, str]:
    pares = {}
    for linha in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if linha.strip() and not linha.startswith("#"):
            nome, _, valor = linha.partition("=")
            pares[nome.lower()] = valor
    return pares


def _build(**campos: Any) -> Settings:
    return Settings(_env_file=None, **campos)


def test_padroes_iguais_ao_env_example() -> None:
    assert _build(**_env_example()) == _build()


def test_campos_e_env_example_coincidem() -> None:
    assert set(_env_example()) == set(Settings.model_fields)


@pytest.mark.parametrize("prov", list(PAGOS))
def test_provedor_pago_exige_chave_e_permissao(prov: str) -> None:
    real, chave = PAGOS[prov]
    extra = {"llm_model": "m"}
    with pytest.raises(ValidationError, match="CONFIG_PAID_PROVIDER_NOT_ALLOWED"):
        _build(**{prov: real, chave: "k", "allow_paid_providers": False}, **extra)
    with pytest.raises(ValidationError, match="CONFIG_PAID_PROVIDER_NOT_ALLOWED"):
        _build(**{prov: real, chave: "", "allow_paid_providers": True}, **extra)
    ok = _build(**{prov: real, chave: "k", "allow_paid_providers": True}, **extra)
    assert getattr(ok, prov) == real


def test_llm_exige_modelo() -> None:
    with pytest.raises(ValidationError, match="CONFIG_LLM_MODEL_REQUIRED"):
        _build(
            llm_provider="openai",
            openai_api_key="k",
            allow_paid_providers=True,
            llm_model="",
        )


@pytest.mark.parametrize("faltando", ["api_key", "suppression_pepper", "crawler_user_agent"])
def test_producao_exige_segredos(faltando: str) -> None:
    campos = {"api_key": "a", "suppression_pepper": "p", "crawler_user_agent": "ua"}
    campos[faltando] = ""
    with pytest.raises(ValidationError, match="CONFIG_MISSING_SECRET"):
        _build(app_env="production", **campos)
    campos[faltando] = "x"
    assert _build(app_env="production", **campos).app_env == "production"


def test_pepper() -> None:
    assert _build(suppression_pepper="").pepper == DEV_PEPPER.encode()
    assert _build(suppression_pepper="çx").pepper == "çx".encode()


def test_repr_nao_vaza_segredos() -> None:
    s = _build(api_key="segredo-da-api", suppression_pepper="segredo-pepper")
    for texto in (repr(s), str(s)):
        assert not re.search("segredo-(da-api|pepper)", texto)
    assert s.api_key.get_secret_value() == "segredo-da-api"


@pytest.mark.parametrize(
    "campo", ["max_company_concurrency", "max_concurrent_jobs", "domain_ttl_days"]
)
def test_inteiros_positivos(campo: str) -> None:
    with pytest.raises(ValidationError):
        _build(**{campo: 0})


def test_orcamento_nao_negativo() -> None:
    with pytest.raises(ValidationError):
        _build(job_default_budget_usd=Decimal("-1"))
    assert _build(job_default_budget_usd=Decimal("0")).job_default_budget_usd == 0
