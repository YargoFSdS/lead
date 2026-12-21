from __future__ import annotations

import pytest

from app.core import errors as e

CODES = {
    e.AppError: "APP_ERROR",
    e.RetryableError: "RETRYABLE",
    e.PermanentError: "PERMANENT",
    e.ConfigError: "CONFIG_ERROR",
    e.TariffNotFoundError: "TARIFF_NOT_FOUND",
    e.BudgetExceededError: "BUDGET_EXCEEDED",
    e.ProviderTemporaryError: "PROVIDER_TEMPORARY",
    e.ProviderTimeoutError: "PROVIDER_TIMEOUT",
    e.ProviderRateLimitedError: "PROVIDER_RATE_LIMITED",
    e.ProviderPermanentError: "PROVIDER_PERMANENT",
    e.ProviderAuthError: "PROVIDER_AUTH",
    e.NotFoundError: "NOT_FOUND",
    e.ConflictError: "CONFLICT",
    e.SuppressedError: "SUPPRESSED",
}


@pytest.mark.parametrize(("cls", "code"), list(CODES.items()))
def test_error_code_da_spec(cls: type[e.AppError], code: str) -> None:
    assert cls.error_code == code
    assert cls().code == code


def test_retryable() -> None:
    assert e.RetryableError().retryable is True
    assert e.PermanentError().retryable is False
    assert e.ProviderTimeoutError().retryable is True


def test_codigo_da_instancia_sobrepoe() -> None:
    err = e.PermanentError("x", error_code="DOMAIN_X")
    assert err.code == "DOMAIN_X"
    assert e.PermanentError.error_code == "PERMANENT"
    assert str(err) == "x"


def test_retry_after() -> None:
    assert e.AppError(retry_after_seconds=3).retry_after_seconds == 3
    assert e.AppError().retry_after_seconds is None


def test_budget_nao_e_retentavel_nem_definitivo() -> None:
    assert not isinstance(e.BudgetExceededError(), (e.RetryableError, e.PermanentError))
    assert e.BudgetExceededError().retryable is False


def test_hierarquia() -> None:
    assert issubclass(e.ProviderTimeoutError, e.ProviderTemporaryError)
    assert issubclass(e.ProviderTemporaryError, e.RetryableError)
    assert issubclass(e.ProviderRateLimitedError, e.RetryableError)
    for cls in (e.ConfigError, e.ProviderAuthError, e.SuppressedError, e.NotFoundError):
        assert issubclass(cls, e.PermanentError)
