"""Candidatos de origem gratuita, frescor e herança por raiz (spec 03, R1–R5)."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import normalize_fqdn
from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    EmailDomainKind,
)
from app.repositories import company_domains as company_domains_repo
from app.repositories.models import CompanyDomainRow, CompanyRow
from app.repositories.types import LinkDecision
from app.services.domain_discovery import queries
from app.services.domain_discovery.blocklist import Blocklist
from app.services.domain_discovery.constants import RULE_VERSION
from app.services.domain_discovery.views import LinkView, RegistryView

logger = logging.getLogger(__name__)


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


async def _revoke_lost_origins(
    session: AsyncSession,
    company: CompanyRow,
    origins: set[tuple[UUID, DomainLinkKind]],
    *,
    now: datetime,
) -> list[LinkView]:
    """R4: herança sem origem original vira `REVIEW_REQUIRED` (`INHERITANCE_REVOKED`).

    `decide_link` não grava `CANDIDATE`; `rule_version` fica no valor "não definido", então o
    vínculo não é fresco e a avaliação própria roda de novo (`is_decision_fresh`). Devolve os
    vínculos revogados agora.
    """
    revoked: list[LinkView] = []
    for link in await queries.inherited_group_links(session, company.id):
        if (link.domain_id, link.kind) in origins:
            continue
        applied = await company_domains_repo.decide_link(
            session,
            LinkDecision(
                company_id=company.id,
                domain_id=link.domain_id,
                kind=link.kind,
                source=DomainSource.GROUP,
                status=DomainLinkStatus.REVIEW_REQUIRED,
                decided_by=DecidedBy.RULE,
                inherited=False,
                reasons=("INHERITANCE_REVOKED",),
            ),
            now=now,
        )
        if applied:
            revoked.append(link)
            logger.info(
                "domain.inheritance_revoked",
                extra={
                    "company_id": str(company.id),
                    "domain_id": str(link.domain_id),
                    "fqdn": link.fqdn,
                },
            )
    return revoked


async def _eligible_origins(
    session: AsyncSession,
    company: CompanyRow,
    *,
    blocklist: Blocklist,
    now: datetime,
    ttl_days: int,
) -> list[LinkView]:
    links = await queries.root_confirmed_links(
        session, company.cnpj_root, exclude_company_id=company.id, now=now, ttl_days=ttl_days
    )
    return [
        link
        for link in links
        if not link.domain_is_shared and blocklist.category_of(link.fqdn) is None
    ]


async def revoke_lost_inheritance(
    session: AsyncSession,
    company: CompanyRow,
    *,
    blocklist: Blocklist,
    now: datetime,
    ttl_days: int = 90,
) -> list[LinkView]:
    """R4: só revoga a herança sem origem original fresca; devolve o que foi revogado."""
    eligible = await _eligible_origins(
        session, company, blocklist=blocklist, now=now, ttl_days=ttl_days
    )
    return await _revoke_lost_origins(
        session, company, {(link.domain_id, link.kind) for link in eligible}, now=now
    )


async def reject_stuck_revoked(
    session: AsyncSession,
    company_id: UUID,
    links: Sequence[LinkView],
    *,
    reason: str,
    now: datetime,
) -> int:
    """R4: revogado que a avaliação não decidiu (ilegível, blocklist) vira `REJECTED` pela regra.

    Só toca vínculo ainda revogado e sem avaliação da regra vigente; o `REJECTED` grava a
    `rule_version` vigente, então não volta a ser pendente (sem laço). Devolve quantos gravou.
    """
    pending = {link.link_id for link in await queries.pending_revoked_links(session, company_id)}
    done = 0
    for link in links:
        if link.link_id not in pending:
            continue
        applied = await company_domains_repo.decide_link(
            session,
            LinkDecision(
                company_id=company_id,
                domain_id=link.domain_id,
                kind=link.kind,
                source=DomainSource.GROUP,
                status=DomainLinkStatus.REJECTED,
                decided_by=DecidedBy.RULE,
                inherited=False,
                rule_version=RULE_VERSION,
                reasons=(reason,),
            ),
            now=now,
        )
        done += 1 if applied else 0
    return done


def with_revoked(known: list[KnownCandidate], revoked: Sequence[LinkView]) -> list[KnownCandidate]:
    """R4: vínculo revogado entra na avaliação própria, só por regra (fonte `HEURISTIC`).

    `HEURISTIC` não é origem forte (nunca confirma só pelo nome) e nunca é `GROUP`, então a
    avaliação não reintroduz herança. Se o FQDN já é candidato conhecido, só soma o tipo.
    """
    result = list(known)
    for link in revoked:
        index = next((i for i, k in enumerate(result) if k.candidate.fqdn == link.fqdn), None)
        if index is None:
            result.append(
                KnownCandidate(
                    candidate=Candidate(
                        fqdn=link.fqdn, source=DomainSource.HEURISTIC, kind=link.kind
                    ),
                    also_kinds=(),
                )
            )
            continue
        item = result[index]
        if link.kind is item.candidate.kind or link.kind in item.also_kinds:
            continue
        result[index] = KnownCandidate(item.candidate, (*item.also_kinds, link.kind))
    return result


async def inherit_from_root(
    session: AsyncSession,
    company: CompanyRow,
    *,
    blocklist: Blocklist,
    now: datetime,
    ttl_days: int = 90,
    grant: bool = True,
) -> int:
    """Herda por raiz os domínios confirmados de outras empresas do mesmo `cnpj_root` (R4, D3-1).

    Só vínculo original (não herdado) serve de origem; decisão própria fresca (REJECTED ou
    REVIEW_REQUIRED) nunca é sobrescrita; herança sem origem é revogada. Com
    `grant=False` só revoga. Sem evidência ligada (`attach_evidence` não é chamado). Devolve
    quantos vínculos ficaram herdados agora; rodar de novo não conta o que já estava herdado.
    """
    eligible = await _eligible_origins(
        session, company, blocklist=blocklist, now=now, ttl_days=ttl_days
    )
    await _revoke_lost_origins(
        session, company, {(link.domain_id, link.kind) for link in eligible}, now=now
    )
    inherited = 0
    for link in eligible if grant else ():
        own = await queries.domain_links(session, company.id, link.domain_id)
        if any(
            row.status in (DomainLinkStatus.REJECTED, DomainLinkStatus.REVIEW_REQUIRED)
            and (
                row.decided_by is DecidedBy.HUMAN  # decisão humana vale sem frescor
                or is_decision_fresh(row, now=now, rule_version=RULE_VERSION, ttl_days=ttl_days)
            )
            for row in own  # guarda por domínio, em qualquer tipo (sem eco entre tipos)
        ):
            continue
        before = next((row for row in own if row.kind is link.kind), None)
        already = (
            before is not None
            and before.inherited
            and before.status is DomainLinkStatus.CONFIRMED
            and before.source is DomainSource.GROUP
        )
        applied = await company_domains_repo.decide_link(
            session,
            LinkDecision(
                company_id=company.id,
                domain_id=link.domain_id,
                kind=link.kind,
                source=DomainSource.GROUP,
                status=DomainLinkStatus.CONFIRMED,
                decided_by=DecidedBy.RULE,
                inherited=True,
                rule_version=RULE_VERSION,
                confidence=0.95,
                reasons=("INHERITED_FROM_ROOT",),
            ),
            now=now,
        )
        if applied and not already:
            inherited += 1
            logger.info(
                "domain.inherited",
                extra={
                    "company_id": str(company.id),
                    "domain": link.fqdn,
                    "source": DomainSource.GROUP.value,
                    "status": DomainLinkStatus.CONFIRMED.value,
                    "decided_by": DecidedBy.RULE.value,
                    "rule_version": RULE_VERSION,
                    "reasons": ["INHERITED_FROM_ROOT"],
                },
            )
    return inherited
