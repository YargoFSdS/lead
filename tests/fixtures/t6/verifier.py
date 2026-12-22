"""Dublê de EmailVerifier da T6 (spec 06, §9). Sem rede e sem custo real.

Roteiro por endereço, depois por domínio, depois o geral. Sem roteiro: UNKNOWN com units=0.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.usage import Charge, current_charge, report_usage
from app.domain.enums import EmailCheckStatus
from app.domain.models import EmailVerificationResult

_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class _Roteiro:
    status: EmailCheckStatus | None
    units: int | None
    reason: str | None
    error: Exception | None


_Chave = tuple[str, str | None]


class ScriptedEmailVerifier:
    name: str = "fake"

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.charges_seen: list[Charge | None] = []
        self.on_verify: Callable[[str], Awaitable[None]] | None = None
        self._roteiros: dict[_Chave, _Roteiro] = {}

    def respond(
        self,
        email: str | None,
        status: EmailCheckStatus,
        *,
        units: int | None = 1,
        domain: str | None = None,
        reason: str | None = None,
    ) -> None:
        self._roteiros[_chave(email, domain)] = _Roteiro(status, units, reason, None)

    def fail(self, email: str | None, error: Exception) -> None:
        self._roteiros[_chave(email, None)] = _Roteiro(None, None, None, error)

    def set_status(self, email: str, status: EmailCheckStatus) -> None:
        self.respond(email, status)

    async def verify(self, email: str) -> EmailVerificationResult:
        self.calls.append(email)
        self.charges_seen.append(current_charge.get())
        await asyncio.sleep(0)
        if self.on_verify is not None:
            await self.on_verify(email)
        roteiro = self._procura(email)
        if roteiro is None:
            report_usage(units=0)
            return EmailVerificationResult(
                email=email, status=EmailCheckStatus.UNKNOWN, provider=self.name, checked_at=_EPOCH
            )
        if roteiro.error is not None:
            raise roteiro.error
        if roteiro.units is not None:
            report_usage(units=roteiro.units)
        metadata: dict[str, str] = {}
        if roteiro.reason is not None:
            metadata["reason"] = roteiro.reason
        assert roteiro.status is not None
        return EmailVerificationResult(
            email=email,
            status=roteiro.status,
            provider=self.name,
            checked_at=_EPOCH,
            metadata_minimized=metadata,
        )

    def _procura(self, email: str) -> _Roteiro | None:
        dominio = email.rsplit("@", 1)[-1].lower()
        for chave in ((email, None), (None, dominio), (None, None)):
            if chave in self._roteiros:
                return self._roteiros[chave]
        return None


def _chave(email: str | None, domain: str | None) -> _Chave:
    if email is not None:
        return (email, None)
    if domain is not None:
        return (None, domain.lower())
    return (None, None)
