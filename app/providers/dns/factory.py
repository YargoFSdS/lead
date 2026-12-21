"""Fábrica do DnsResolver (stub da Fase 0; T6 substitui). Spec 00, §5.9."""

from app.core.settings import Settings
from app.domain.ports import DnsResolver
from app.providers.fakes import FakeDnsResolver


def build_dns_resolver(settings: Settings) -> DnsResolver:
    return FakeDnsResolver()
