"""Hierarquia de erros da aplicação (spec 00 §5.1.3, R12)."""

from __future__ import annotations

from typing import ClassVar


class AppError(Exception):
    error_code: ClassVar[str] = "APP_ERROR"
    retryable: ClassVar[bool] = False

    code: str
    retry_after_seconds: float | None

    def __init__(
        self,
        message: str = "",
        *,
        error_code: str | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.code = error_code if error_code is not None else type(self).error_code
        self.retry_after_seconds = retry_after_seconds


class RetryableError(AppError):
    error_code = "RETRYABLE"
    retryable = True


class PermanentError(AppError):
    error_code = "PERMANENT"


class ConfigError(PermanentError):
    error_code = "CONFIG_ERROR"


class TariffNotFoundError(PermanentError):
    error_code = "TARIFF_NOT_FOUND"


class BudgetExceededError(AppError):
    """Sem saldo no orçamento do job. Não é retentável nem definitivo: o worker estaciona o item."""

    error_code = "BUDGET_EXCEEDED"


class ProviderTemporaryError(RetryableError):  # 5xx, timeout, erro de rede do provedor
    error_code = "PROVIDER_TEMPORARY"


class ProviderTimeoutError(ProviderTemporaryError):  # a chamada ao provedor estourou o tempo
    error_code = "PROVIDER_TIMEOUT"


class ProviderRateLimitedError(RetryableError):  # 429; retry_after_seconds = Retry-After
    error_code = "PROVIDER_RATE_LIMITED"


class ProviderPermanentError(PermanentError):  # 4xx que não seja 429, resposta fora do contrato
    error_code = "PROVIDER_PERMANENT"


class ProviderAuthError(PermanentError):  # 401/403
    error_code = "PROVIDER_AUTH"


class NotFoundError(PermanentError):
    error_code = "NOT_FOUND"


class ConflictError(PermanentError):
    error_code = "CONFLICT"


class SuppressedError(PermanentError):
    error_code = "SUPPRESSED"
