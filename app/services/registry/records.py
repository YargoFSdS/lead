"""Funções puras da leitura da lista do RadarLead (spec 02 Parte I, R18 e R20)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from app.core.normalize import email_domain, normalize_email, normalize_fqdn
from app.domain.enums import EmailDomainKind, RegistryStatus
from app.repositories.types import RegistryRecordUpsert

_FORMULA_PREFIXES = frozenset("=+-@")


@dataclass(frozen=True, slots=True)
class EmailSignal:
    domain: str | None
    kind: EmailDomainKind | None
    invalid: bool


def clean_list_cell(raw: str | None) -> str | None:
    if raw is None:
        return None
    value = raw.strip()
    if len(value) >= 2 and value[0] == "'" and value[1] in _FORMULA_PREFIXES:
        value = value[1:]
    return value or None


def email_signal(
    cell: str | None,
    *,
    is_free_domain: Callable[[str], bool],
    shared_domains: frozenset[str],
) -> EmailSignal:
    value = clean_list_cell(cell)
    if value is None:
        return EmailSignal(domain=None, kind=None, invalid=False)
    email = normalize_email(value)
    if email is None:
        return EmailSignal(domain=None, kind=None, invalid=True)
    domain = normalize_fqdn(email_domain(email))
    if domain is None:
        return EmailSignal(domain=None, kind=None, invalid=True)
    if is_free_domain(domain):
        return EmailSignal(domain=domain, kind=EmailDomainKind.FREE_PROVIDER, invalid=False)
    if domain in shared_domains:
        return EmailSignal(domain=domain, kind=EmailDomainKind.SHARED, invalid=False)
    return EmailSignal(domain=domain, kind=EmailDomainKind.CORPORATE, invalid=False)


def build_record(
    *,
    cnpj: str,
    email_cell: str | None,
    snapshot: str,
    is_free_domain: Callable[[str], bool],
    shared_domains: frozenset[str],
) -> tuple[RegistryRecordUpsert, EmailSignal]:
    signal = email_signal(email_cell, is_free_domain=is_free_domain, shared_domains=shared_domains)
    record = RegistryRecordUpsert(
        cnpj=cnpj,
        status=RegistryStatus.ACTIVE,
        status_date=None,
        is_head=cnpj[8:12] == "0001",
        legal_nature_code=None,
        cnae_main=None,
        email_domain=signal.domain,
        email_domain_kind=signal.kind,
        snapshot=snapshot,
    )
    return record, signal
