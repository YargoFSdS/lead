"""Adaptador do MillionVerifier (spec 06, §5.5 e §5.6; R18). Esqueleto da T6-16."""

from __future__ import annotations

import httpx

from app.domain.constants import MILLIONVERIFIER_TIMEOUT_SECONDS
from app.domain.models import EmailVerificationResult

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
        raise NotImplementedError("T6: MillionVerifierEmailVerifier.verify")
