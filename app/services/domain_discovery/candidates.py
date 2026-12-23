"""Candidatos de origem gratuita, frescor e herança por raiz (spec 03, R1–R5)."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DomainLinkKind, DomainSource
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


def collect_known(
    links: Sequence[LinkView],
    contact_domains: Sequence[str],
    registry: RegistryView | None,
    *,
    is_free_email: Callable[[str], bool],
) -> list[KnownCandidate]:
    raise NotImplementedError("T3: collect_known")


def is_decision_fresh(
    link: LinkView | CompanyDomainRow, *, now: datetime, rule_version: str, ttl_days: int
) -> bool:
    raise NotImplementedError("T3: is_decision_fresh")


def precheck(
    link: LinkView | None, *, now: datetime, rule_version: str, ttl_days: int
) -> Literal["EVALUATE", "HUMAN", "FRESH"]:
    raise NotImplementedError("T3: precheck")


async def inherit_from_root(
    session: AsyncSession, company: CompanyRow, *, blocklist: Blocklist, now: datetime
) -> int:
    raise NotImplementedError("T3: inherit_from_root")
