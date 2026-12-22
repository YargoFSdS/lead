"""Adaptador do MillionVerifier (spec 06, §5.5 e §5.6; R18)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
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
_RESULT_LOG = re.compile(r"[a-z_]{1,32}")
_CORPO_MAXIMO_BYTES = 64 * 1024
_RETRY_AFTER_MAXIMO_SEGUNDOS = 3600
_RETRY_AFTER_MAXIMO_DIGITOS = 6
_HOSTS_DE_TESTE = ("localhost", "127.0.0.1")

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


def _checked_at(headers: httpx.Headers) -> datetime:
    cabecalho = headers.get("Date")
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
    Independe de `configure_logging` (que está em `app/core`, congelado). Filtros de logger só
    valem para registros emitidos nele mesmo, por isso os filhos do httpcore são listados.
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


_LOGGERS_PROTEGIDOS = (
    "httpx",
    "httpcore",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
)


def _proteger_logs(api_key: str, base_url: str) -> None:
    _FILTRO.registrar(api_key, urlsplit(base_url).hostname or "")
    for nome in _LOGGERS_PROTEGIDOS:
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
    if not (valor.isascii() and valor.isdecimal()) or len(valor) > _RETRY_AFTER_MAXIMO_DIGITOS:
        return None
    return min(int(valor), _RETRY_AFTER_MAXIMO_SEGUNDOS)


class _CorpoGrande(Exception):
    """Corpo acima do teto; usada só dentro do módulo, nunca chega ao chamador."""


def _base_url_valida(base_url: str) -> bool:
    partes = urlsplit(base_url)
    if partes.scheme == "https":
        return True
    host = partes.hostname or ""
    return partes.scheme == "http" and (host in _HOSTS_DE_TESTE or host.endswith(".example"))


def _erro_de_status(response: httpx.Response) -> Exception:
    """Traduz HTTP != 200 (spec 06, R18). Mensagens fixas: nunca URL, corpo nem `str(exc)`."""
    erro = _traduz_status(response)
    _log.warning(
        "t6.verifier.failure",
        extra={"error_code": getattr(erro, "code", ""), "http_status": response.status_code},
    )
    return erro


def _traduz_status(response: httpx.Response) -> Exception:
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
        if not _base_url_valida(base_url):
            raise ValueError("base_url deve usar https")
        self._api_key = api_key
        self._client = client
        self._timeout_seconds = timeout_seconds
        self._base_url = base_url
        _proteger_logs(api_key, base_url)

    async def _buscar(self, email: str) -> tuple[httpx.Response, bytes]:
        async with self._client.stream(
            "GET",
            f"{self._base_url}/api/v3",
            params={"api": self._api_key, "email": email, "timeout": int(self._timeout_seconds)},
            headers={"Accept-Encoding": "identity"},
            timeout=self._timeout_seconds + _FOLGA_CLIENTE_SEGUNDOS,
            follow_redirects=False,
        ) as response:
            if response.status_code != 200:
                return response, b""
            partes: list[bytes] = []
            total = 0
            async for pedaco in response.aiter_raw():
                total += len(pedaco)
                if total > _CORPO_MAXIMO_BYTES:
                    raise _CorpoGrande
                partes.append(pedaco)
            return response, b"".join(partes)

    async def verify(self, email: str) -> EmailVerificationResult:
        # A falha é levantada fora do `except` para que `__context__` fique limpo: a exceção
        # original pode carregar a URL com a chave e o e-mail.
        falha: Exception | None = None
        try:
            async with asyncio.timeout(self._timeout_seconds + _FOLGA_CLIENTE_SEGUNDOS):
                response, bruto = await self._buscar(email)
        except (httpx.TimeoutException, TimeoutError):
            falha = ProviderTimeoutError(
                "tempo esgotado no verificador de e-mail", error_code="EMAIL_VERIFIER_TIMEOUT"
            )
        except (_CorpoGrande, httpx.DecodingError):
            falha = _resposta_invalida()
        except httpx.HTTPError:
            falha = _indisponivel()
        if falha is not None:
            raise falha
        if response.status_code != 200:
            raise _erro_de_status(response)
        try:
            corpo: Any = json.loads(bruto)
        except (ValueError, RecursionError):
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
            visivel = result if _RESULT_LOG.fullmatch(result) else "nonconforming"
            _log.warning("t6.verifier.unmapped_result", extra={"result": visivel})
        status, unidades, motivo = mapeado
        report_usage(units=unidades, metadata={"http_status": 200})
        return EmailVerificationResult(
            email=email,
            status=status,
            provider=self.name,
            checked_at=_checked_at(response.headers),
            metadata_minimized={} if motivo is None else {"reason": motivo},
        )
