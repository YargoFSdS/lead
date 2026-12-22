"""Adaptador do MillionVerifier (spec 06, §5.5 e §5.6; R18). Esqueleto da T6-16."""

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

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


_TIMEOUT_MINIMO_SEGUNDOS = 2.0
_TIMEOUT_MAXIMO_SEGUNDOS = 60.0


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
        except httpx.HTTPError:
            raise NotImplementedError("T6: MillionVerifierEmailVerifier falhas") from None
        if response.status_code != 200:
            raise NotImplementedError("T6: MillionVerifierEmailVerifier falhas")
        try:
            corpo: Any = response.json()
        except ValueError:
            raise NotImplementedError("T6: MillionVerifierEmailVerifier falhas") from None
        if (
            not isinstance(corpo, dict)
            or not isinstance(corpo.get("result"), str)
            or corpo.get("error")
        ):
            raise NotImplementedError("T6: MillionVerifierEmailVerifier falhas")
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
