"""Candidatos de origem gratuita, frescor e herança por raiz (spec 03, R1–R5)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import normalize_fqdn
from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    EmailDomainKind,
)
from app.repositories.models import CompanyDomainRow, CompanyRow
from app.services.domain_discovery.blocklist import Blocklist
from app.services.domain_discovery.views import LinkView, RegistryView


@dataclass(frozen=True, slots=True)
class Candidate:
    fqdn: str  # FQDN canônico (normalize_fqdn): minúsculo, sem "www."
    source: DomainSource
    kind: DomainLinkKind


@dataclass(frozen=True, slots=True)
class KnownCandidate:
    candidate: Candidate
    also_kinds: tuple[DomainLinkKind, ...]  # tipos a mais do mesmo FQDN


_KNOWN_SOURCES = (DomainSource.INFORMED, DomainSource.IMPORT_EMAIL)


def _registry_email_domains(
    links: Sequence[LinkView],
    contact_domains: Sequence[str],
    registry: RegistryView | None,
    *,
    is_free_email: Callable[[str], bool],
) -> list[str]:
    """Domínios REGISTRY_EMAIL: união, sem repetição, de contatos e cadastro (R2, D3-4)."""
    found: set[str] = set()
    cadastro_nao_corporate: str | None = None
    if registry is not None and registry.email_domain is not None:
        cadastro = normalize_fqdn(registry.email_domain)
        if registry.email_domain_kind is EmailDomainKind.CORPORATE:
            if cadastro is not None:
                found.add(cadastro)
        else:
            cadastro_nao_corporate = cadastro

    for link in links:
        if link.source is DomainSource.REGISTRY_EMAIL and link.decided_by is not DecidedBy.HUMAN:
            found.add(link.fqdn)

    for raw in contact_domains:
        fqdn = normalize_fqdn(raw)
        if fqdn is None or fqdn == cadastro_nao_corporate:
            continue
        found.add(fqdn)

    return sorted(fqdn for fqdn in found if not is_free_email(fqdn))


def collect_known(
    links: Sequence[LinkView],
    contact_domains: Sequence[str],
    registry: RegistryView | None,
    *,
    is_free_email: Callable[[str], bool],
) -> list[KnownCandidate]:
    pending: list[tuple[DomainSource, str, DomainLinkKind]] = []
    for source in _KNOWN_SOURCES:
        for link in links:
            if link.source is not source or link.decided_by is DecidedBy.HUMAN:
                continue
            if is_free_email(link.fqdn):
                continue
            pending.append((source, link.fqdn, link.kind))
    for fqdn in _registry_email_domains(
        links, contact_domains, registry, is_free_email=is_free_email
    ):
        pending.append((DomainSource.REGISTRY_EMAIL, fqdn, DomainLinkKind.EMAIL))

    grouped: dict[str, list[tuple[DomainSource, DomainLinkKind]]] = {}
    for source, fqdn, kind in pending:
        grouped.setdefault(fqdn, []).append((source, kind))

    result: list[KnownCandidate] = []
    for fqdn, entries in grouped.items():
        source, kind = entries[0]
        also: list[DomainLinkKind] = []
        for _, other_kind in entries[1:]:
            if other_kind is not kind and other_kind not in also:
                also.append(other_kind)
        result.append(
            KnownCandidate(
                candidate=Candidate(fqdn=fqdn, source=source, kind=kind),
                also_kinds=tuple(also),
            )
        )
    return result


def is_decision_fresh(
    link: LinkView | CompanyDomainRow, *, now: datetime, rule_version: str, ttl_days: int
) -> bool:
    if link.status is DomainLinkStatus.CANDIDATE:
        return False
    if link.rule_version != rule_version or link.checked_at is None:
        return False
    return link.checked_at + timedelta(days=ttl_days) > now


def precheck(
    link: LinkView | None, *, now: datetime, rule_version: str, ttl_days: int
) -> Literal["EVALUATE", "HUMAN", "FRESH"]:
    if link is None:
        return "EVALUATE"
    if link.decided_by is DecidedBy.HUMAN:
        return "HUMAN"
    if is_decision_fresh(link, now=now, rule_version=rule_version, ttl_days=ttl_days):
        return "FRESH"
    return "EVALUATE"


async def inherit_from_root(
    session: AsyncSession, company: CompanyRow, *, blocklist: Blocklist, now: datetime
) -> int:
    raise NotImplementedError("T3: inherit_from_root")
