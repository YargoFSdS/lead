"""Adaptador do MillionVerifier (spec 06, §5.5 e §5.6; R18)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.errors import (
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.core.logging import get_logger
from app.core.usage import report_usage
from app.domain.constants import MILLIONVERIFIER_TIMEOUT_SECONDS
from app.domain.enums import EmailCheckStatus
from app.domain.models import EmailVerificationResult

_log = get_logger(__name__)
_CHECKED_AT_PADRAO = datetime(2000, 1, 1, tzinfo=UTC)
_FOLGA_CLIENTE_SEGUNDOS = 5.0
_RESULT_MAX_LOG = 40

# result (minúsculas) -> (status, unidades cobradas, reason). Spec 06 §5.6.
_MAPA: dict[str, tuple[EmailCheckStatus, int, str | None]] = {
    "ok": (EmailCheckStatus.DELIVERABLE, 1, None),
    "catch_all": (EmailCheckStatus.CATCH_ALL, 0, None),
    "unknown": (EmailCheckStatus.UNKNOWN, 0, None),
    "error": (EmailCheckStatus.TEMPORARY_ERROR, 0, "provider_error"),
    "disposable": (EmailCheckStatus.UNDELIVERABLE, 1, "disposable"),
    "invalid": (EmailCheckStatus.UNDELIVERABLE, 1, None),
}
_NAO_MAPEADO = (EmailCheckStatus.UNKNOWN, 1, "unmapped_result")


def _checked_at(response: httpx.Response) -> datetime:
    cabecalho = response.headers.get("Date")
    if cabecalho is None:
        return _CHECKED_AT_PADRAO
    try:
        data = parsedate_to_datetime(cabecalho)
    except (TypeError, ValueError):
        return _CHECKED_AT_PADRAO
    if data.tzinfo is None:
        data = data.replace(tzinfo=UTC)
    return data.astimezone(UTC)


class _FiltroSegredos(logging.Filter):
    """Descarta registros dos loggers do httpx que citam a chave ou o host do provedor.

    O httpx grava em INFO `HTTP Request: GET <url completa>`, e a chave e o e-mail vão na query
    string. O logger `httpx` é global, então o filtro só atinge registros que contenham um
    segredo registrado por um adaptador (a chave ou o host dele); o resto passa intacto.
    Independe de `configure_logging` (que está em `app/core`, congelado).
    """

    def __init__(self) -> None:
        super().__init__()
        self._segredos: set[str] = set()

    def registrar(self, *segredos: str) -> None:
        self._segredos.update(s for s in segredos if s)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            texto = record.getMessage()
        except Exception:
            return False
        return not any(segredo in texto for segredo in self._segredos)


_FILTRO = _FiltroSegredos()


def _proteger_logs(api_key: str, base_url: str) -> None:
    _FILTRO.registrar(api_key, urlsplit(base_url).hostname or "")
    for nome in ("httpx", "httpcore"):
        alvo = logging.getLogger(nome)
        if _FILTRO not in alvo.filters:
            alvo.addFilter(_FILTRO)


_TIMEOUT_MINIMO_SEGUNDOS = 2.0
_TIMEOUT_MAXIMO_SEGUNDOS = 60.0


def _indisponivel() -> ProviderTemporaryError:
    return ProviderTemporaryError(
        "verificador de e-mail indisponível", error_code="EMAIL_VERIFIER_UNAVAILABLE"
    )


def _resposta_invalida() -> ProviderTemporaryError:
    return ProviderTemporaryError(
        "resposta inválida do verificador de e-mail", error_code="EMAIL_VERIFIER_BAD_RESPONSE"
    )


def _retry_after(response: httpx.Response) -> int | None:
    valor = response.headers.get("Retry-After", "").strip()
    return int(valor) if valor.isascii() and valor.isdecimal() else None


def _erro_de_status(response: httpx.Response) -> Exception:
    """Traduz HTTP != 200 (spec 06, R18). Mensagens fixas: nunca URL, corpo nem `str(exc)`."""
    status = response.status_code
    if status == 429:
        return ProviderRateLimitedError(
            "limite de requisições do verificador de e-mail",
            error_code="EMAIL_VERIFIER_RATE_LIMIT",
            retry_after_seconds=_retry_after(response),
        )
    if status >= 500:
        return _indisponivel()
    if status in (401, 403):
        return ProviderAuthError(
            "credencial do verificador de e-mail recusada", error_code="EMAIL_VERIFIER_AUTH"
        )
    if 400 <= status < 500:
        return ProviderPermanentError(
            "verificador de e-mail recusou a chamada", error_code="EMAIL_VERIFIER_REJECTED"
        )
    return _resposta_invalida()  # 1xx, 204, 3xx (sem seguir redirecionamento; P10)


class MillionVerifierEmailVerifier:
    """Implementa `EmailVerifier` (spec 00 §5.4.2). Não fecha o cliente HTTP (decisão D6-3)."""

    name: str = "millionverifier"  # igual ao provider da tarifa

    def __init__(
        self,
        *,
        api_key: str,
        client: httpx.AsyncClient,
        timeout_seconds: float = MILLIONVERIFIER_TIMEOUT_SECONDS,
        base_url: str = "https://api.millionverifier.com",
    ) -> None:
        if not _TIMEOUT_MINIMO_SEGUNDOS <= timeout_seconds <= _TIMEOUT_MAXIMO_SEGUNDOS:
            raise ValueError("timeout_seconds deve estar entre 2 e 60")
        self._api_key = api_key
        self._client = client
        self._timeout_seconds = timeout_seconds
        self._base_url = base_url
        _proteger_logs(api_key, base_url)

    async def verify(self, email: str) -> EmailVerificationResult:
        try:
            response = await self._client.get(
                f"{self._base_url}/api/v3",
                params={
                    "api": self._api_key,
                    "email": email,
                    "timeout": int(self._timeout_seconds),
                },
                timeout=self._timeout_seconds + _FOLGA_CLIENTE_SEGUNDOS,
            )
        except httpx.TimeoutException:
            raise ProviderTimeoutError(
                "tempo esgotado no verificador de e-mail", error_code="EMAIL_VERIFIER_TIMEOUT"
            ) from None
        except httpx.TransportError:
            raise _indisponivel() from None
        if response.status_code != 200:
            raise _erro_de_status(response)
        try:
            corpo: Any = response.json()
        except ValueError:
            raise _resposta_invalida() from None
        if not isinstance(corpo, dict):
            raise _resposta_invalida()
        if corpo.get("error"):
            raise ProviderPermanentError(
                "verificador de e-mail recusou a chamada", error_code="EMAIL_VERIFIER_REJECTED"
            )
        if not isinstance(corpo.get("result"), str):
            raise _resposta_invalida()
        result = corpo["result"].lower()
        mapeado = _MAPA.get(result)
        if mapeado is None:
            mapeado = _NAO_MAPEADO
            _log.warning("t6.verifier.unmapped_result", extra={"result": result[:_RESULT_MAX_LOG]})
        status, unidades, motivo = mapeado
        report_usage(units=unidades, metadata={"http_status": 200})
        return EmailVerificationResult(
            email=email,
            status=status,
            provider=self.name,
            checked_at=_checked_at(response),
            metadata_minimized={} if motivo is None else {"reason": motivo},
        )
