"""Resolvedor DNS real sobre dnspython (spec 06 §5.1, R1 a R6). T6-01: esqueleto.

As consultas e a classificação chegam nas tarefas T6-02 (endereços) e T6-03 (MX).
"""

from __future__ import annotations

import dns.asyncresolver

from app.domain.models import HostResolution, MxResolution


class DnspythonResolver:
    """Implementa `app.domain.ports.DnsResolver` com dnspython assíncrono."""

    def __init__(
        self,
        *,
        timeout_seconds: float,
        lifetime_seconds: float,
        resolver: dns.asyncresolver.Resolver | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.lifetime_seconds = lifetime_seconds
        self._resolver = resolver if resolver is not None else dns.asyncresolver.Resolver()
        self._resolver.timeout = timeout_seconds

    async def resolve_host(self, fqdn: str) -> HostResolution:
        raise NotImplementedError("T6: DnspythonResolver.resolve_host")

    async def resolve_mx(self, fqdn: str) -> MxResolution:
        raise NotImplementedError("T6: DnspythonResolver.resolve_mx")
