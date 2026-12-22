"""Fábrica do DnsResolver (spec 00 §5.9): resolvedor real sobre dnspython."""

from app.core.settings import Settings
from app.domain.constants import DNS_LIFETIME_SECONDS, DNS_TIMEOUT_SECONDS
from app.domain.ports import DnsResolver
from app.providers.dns.dnspython_resolver import DnspythonResolver


def build_dns_resolver(settings: Settings) -> DnsResolver:
    return DnspythonResolver(
        timeout_seconds=DNS_TIMEOUT_SECONDS, lifetime_seconds=DNS_LIFETIME_SECONDS
    )
