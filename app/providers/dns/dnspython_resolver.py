"""Resolvedor DNS real sobre dnspython (spec 06 §5.1, R1 a R6). T6-02: endereços do host.

Endereços (T6-02) e MX com fallback implícito e Null MX (T6-03).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Literal

import dns.asyncresolver
import dns.exception
import dns.name
import dns.resolver

from app.domain.enums import DnsStatus, MxStatus
from app.domain.models import HostResolution, MxHost, MxResolution

_LABEL = re.compile(r"[a-z0-9-]{1,63}")
_MAX_NAME = 253

_Outcome = Literal["records", "empty", "nxdomain", "temporary"]


def normalize_dns_name(fqdn: str) -> str | None:
    """R6(a): nome normalizado (strip, minúsculas, um ponto final removido) ou None se inválido."""
    name = fqdn.strip().lower()
    if name.endswith("."):
        name = name[:-1]
    if not name or len(name) > _MAX_NAME:
        return None
    labels = name.split(".")
    if len(labels) < 2:
        return None
    for label in labels:
        if _LABEL.fullmatch(label) is None or label.startswith("-") or label.endswith("-"):
            return None
    if labels[-1].isdigit():
        return None
    return name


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

    async def _query(self, name: str, rdtype: str) -> tuple[_Outcome, Sequence[Any]]:
        """Uma consulta classificada conforme a tabela de R5. Nunca levanta para falha de DNS."""
        try:
            answer = await self._resolver.resolve(
                name + ".",
                rdtype,
                raise_on_no_answer=False,
                lifetime=self.lifetime_seconds,
                search=False,
            )
        except (dns.resolver.NXDOMAIN, dns.resolver.YXDOMAIN):
            return "nxdomain", ()
        except dns.resolver.NoAnswer:
            return "empty", ()
        except (dns.exception.DNSException, OSError):
            return "temporary", ()
        rrset = answer.rrset
        if rrset is None or len(rrset) == 0:
            return "empty", ()
        return "records", tuple(rrset)

    async def resolve_host(self, fqdn: str) -> HostResolution:
        name = normalize_dns_name(fqdn)
        if name is None:
            return HostResolution(fqdn=fqdn.strip(), status=DnsStatus.NXDOMAIN)
        return await self._resolve_addresses(name)

    async def _resolve_addresses(self, name: str) -> HostResolution:
        outcomes = [await self._query(name, "A"), await self._query(name, "AAAA")]
        addresses: list[str] = []
        for kind, rdatas in outcomes:
            if kind == "records":
                for rdata in rdatas:
                    address = str(rdata.address)
                    if address not in addresses:
                        addresses.append(address)
        if addresses:
            return HostResolution(fqdn=name, status=DnsStatus.RESOLVES, addresses=tuple(addresses))
        kinds = {kind for kind, _ in outcomes}
        if "nxdomain" in kinds:
            status = DnsStatus.NXDOMAIN
        elif "temporary" in kinds:
            status = DnsStatus.TEMPORARY_ERROR
        else:
            status = DnsStatus.NO_ADDRESS
        return HostResolution(fqdn=name, status=status)

    async def resolve_mx(self, fqdn: str) -> MxResolution:
        name = normalize_dns_name(fqdn)
        if name is None:
            return MxResolution(fqdn=fqdn.strip(), status=MxStatus.NO_MX)
        kind, rdatas = await self._query(name, "MX")
        if kind == "nxdomain":
            return MxResolution(fqdn=name, status=MxStatus.NO_MX)
        if kind == "temporary":
            return MxResolution(fqdn=name, status=MxStatus.TEMPORARY_ERROR)
        if kind == "records":
            null_mx = False
            hosts: set[tuple[int, str]] = set()
            for rdata in rdatas:
                if rdata.exchange == dns.name.root:
                    null_mx = True
                else:
                    hosts.add(
                        (int(rdata.preference), rdata.exchange.to_text(omit_final_dot=True).lower())
                    )
            if hosts:
                ordered = tuple(MxHost(priority=p, exchange=e) for p, e in sorted(hosts))
                return MxResolution(fqdn=name, status=MxStatus.HAS_MX, hosts=ordered)
            if null_mx:
                return MxResolution(fqdn=name, status=MxStatus.NULL_MX)
        # R3: sem MX útil, o próprio nome vale como MX implícito se tiver endereço.
        host = await self._resolve_addresses(name)
        if host.status is DnsStatus.RESOLVES:
            return MxResolution(
                fqdn=name,
                status=MxStatus.IMPLICIT_MX,
                hosts=(MxHost(priority=0, exchange=name),),
            )
        if host.status is DnsStatus.TEMPORARY_ERROR:
            return MxResolution(fqdn=name, status=MxStatus.TEMPORARY_ERROR)
        return MxResolution(fqdn=name, status=MxStatus.NO_MX)
