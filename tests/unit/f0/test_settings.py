from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.errors import ConfigError
from app.core.settings import DEV_PEPPER, Settings, get_settings

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def _ambiente_limpo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings não depende de variáveis do ambiente (ex.: TEST_DATABASE_URL do compose)."""
    for campo in Settings.model_fields:
        monkeypatch.delenv(campo.upper(), raising=False)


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


PEPPER_OK = "p" * 32
API_KEY_OK = "a" * 32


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
    campos = {"api_key": API_KEY_OK, "suppression_pepper": PEPPER_OK, "crawler_user_agent": "ua"}
    for vazio in ("", "   "):
        campos[faltando] = vazio
        with pytest.raises(ValidationError, match="CONFIG_MISSING_SECRET"):
            _build(app_env="production", **campos)
    campos[faltando] = {"suppression_pepper": PEPPER_OK, "api_key": API_KEY_OK}.get(faltando, "x")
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


def _prod(**extra: Any) -> Settings:
    base = {"api_key": API_KEY_OK, "suppression_pepper": PEPPER_OK, "crawler_user_agent": "ua"}
    return _build(app_env="production", **{**base, **extra})


def test_api_key_fraca_em_producao() -> None:
    with pytest.raises(ValidationError, match="CONFIG_WEAK_SECRET") as exc:
        _prod(api_key="a" * 31)
    assert "a" * 31 not in str(exc.value)
    with pytest.raises(ValidationError, match="CONFIG_WEAK_SECRET"):
        _prod(api_key="chave-da-api")
    assert _prod(api_key="a" * 32).api_key.get_secret_value() == "a" * 32
    assert _build(api_key="a").api_key.get_secret_value() == "a"


def test_api_key_vazia_em_producao_continua_missing() -> None:
    with pytest.raises(ValidationError, match="CONFIG_MISSING_SECRET"):
        _prod(api_key="", suppression_pepper="curto")


def test_pepper_fraco_em_producao() -> None:
    with pytest.raises(ValidationError, match="CONFIG_WEAK_SECRET") as exc:
        _prod(suppression_pepper="p" * 31)
    assert "p" * 31 not in str(exc.value)
    assert _prod(suppression_pepper="p" * 32)
    assert _prod(suppression_pepper="ç" * 16)
    with pytest.raises(ValidationError, match="CONFIG_WEAK_SECRET"):
        _prod(suppression_pepper="ç" * 15)
    with pytest.raises(ValidationError, match="CONFIG_WEAK_SECRET"):
        _prod(suppression_pepper=DEV_PEPPER)
    with pytest.raises(ValidationError, match="CONFIG_MISSING_SECRET"):
        _prod(suppression_pepper="")
    assert _build(suppression_pepper="12345").pepper == b"12345"


def test_erro_de_validacao_nao_expoe_valor() -> None:
    with pytest.raises(ValidationError) as exc:
        _build(suppression_pepper=["segredo-pepper"])
    assert "segredo-pepper" not in str(exc.value)


def test_get_settings_sem_segredo_no_erro(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("API_KEY", "chave-secreta-xyz")
    monkeypatch.setenv("SUPPRESSION_PEPPER", "pepper-curto")
    monkeypatch.setenv("CRAWLER_USER_AGENT", "ua")
    get_settings.cache_clear()
    with pytest.raises(ConfigError) as exc:
        get_settings()
    get_settings.cache_clear()
    assert exc.value.code == "CONFIG_WEAK_SECRET"
    assert exc.value.__cause__ is None
    assert exc.value.__suppress_context__ is True
    texto = str(exc.value) + repr(exc.value.args)
    assert "pepper-curto" not in texto
    assert "chave-secreta-xyz" not in texto
    assert "CONFIG_WEAK_SECRET" in texto


@pytest.mark.parametrize("campo", ["job_default_budget_usd", "crawl_timeout_seconds"])
@pytest.mark.parametrize("valor", ["nan", "inf"])
def test_numeros_nao_finitos(campo: str, valor: str) -> None:
    with pytest.raises(ValidationError):
        _build(**{campo: valor})


@pytest.mark.parametrize("ua", ["bot\r\nX-Evil: 1", "bot\x00", "bot\tx", "bot\x7f"])
def test_user_agent_sem_controle(ua: str) -> None:
    with pytest.raises(ValidationError, match="CONFIG_INVALID_VALUE"):
        _build(crawler_user_agent=ua)
    assert _build(crawler_user_agent="Bot/1.0 (+https://x.example)")


def test_ollama_aceito_sem_chave_nem_permissao_paga() -> None:
    ok = _build(llm_provider="ollama", llm_model="qwen2.5:7b", allow_paid_providers=False)
    assert ok.llm_provider == "ollama"
    assert ok.openai_api_key.get_secret_value() == ""


def test_ollama_exige_modelo() -> None:
    with pytest.raises(ValidationError, match="CONFIG_LLM_MODEL_REQUIRED"):
        _build(llm_provider="ollama", llm_model="")


def test_openai_continua_exigindo_chave() -> None:
    with pytest.raises(ValidationError, match="CONFIG_PAID_PROVIDER_NOT_ALLOWED"):
        _build(llm_provider="openai", llm_model="m", openai_api_key="", allow_paid_providers=True)
