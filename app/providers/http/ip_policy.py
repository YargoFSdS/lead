"""R4: política de IP (pura). Só `ipaddress` da biblioteca padrão."""

from __future__ import annotations

import ipaddress
from collections.abc import Sequence
from dataclasses import dataclass

_IPv4 = ipaddress.IPv4Address
_IPv6 = ipaddress.IPv6Address
_Addr = ipaddress.IPv4Address | ipaddress.IPv6Address

_DOC_NETS = tuple(
    ipaddress.ip_network(n)
    for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32")
)

# (c) tradução/túnel que embutem IPv4, mais faixas que o CPython pode tratar como
# globais ou que mudam entre versões: sempre barradas, mesmo com a flag de testes.
_BLOCKED_NETS = tuple(
    ipaddress.ip_network(n)
    for n in (
        "64:ff9b::/96",  # NAT64
        "64:ff9b:1::/48",  # NAT64 local
        "2002::/16",  # 6to4
        "2001::/23",  # Teredo (2001::/32) e atribuições IETF (PCP/TURN anycast)
        "::/96",  # IPv4-compatível (obsoleto)
        "100::/64",  # discard
        "fec0::/10",  # site-local (obsoleto)
        "192.0.0.0/24",  # atribuições IETF (inclui anycast 192.0.0.9/10)
        "192.88.99.0/24",  # relay 6to4
    )
)


def _parse(address: object) -> _Addr | None:
    if not isinstance(address, str) or "%" in address or not address.isascii():
        return None
    try:
        return ipaddress.ip_address(address)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class IpPolicy:
    allow_documentation_ranges: bool = False  # True SOMENTE em testes

    def is_allowed(self, address: str) -> bool:
        ip = _parse(address)
        if ip is None:
            return False
        return self._allowed(ip)

    def _allowed(self, ip: _Addr) -> bool:
        if isinstance(ip, _IPv6) and ip.ipv4_mapped is not None:
            return self._allowed(ip.ipv4_mapped)
        if any(ip in net for net in _BLOCKED_NETS if net.version == ip.version):
            return False
        if self.allow_documentation_ranges and any(
            ip in net for net in _DOC_NETS if net.version == ip.version
        ):
            return True
        if not ip.is_global:
            return False
        return not (
            ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_private
        )

    def choose(self, addresses: Sequence[str]) -> str | None:
        if not addresses:
            return None
        parsed: list[tuple[str, _Addr]] = []
        for text in addresses:
            ip = _parse(text)
            if ip is None or not self._allowed(ip):
                return None
            parsed.append((text, ip))
        for text, ip in parsed:
            if isinstance(ip, _IPv4):
                return text
        return parsed[0][0]
