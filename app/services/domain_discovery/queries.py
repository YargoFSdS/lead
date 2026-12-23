"""Leituras próprias da T3 (somente select, sem escrita)."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
)
from app.repositories.models import (
    CompanyDomainRow,
    CompanyRow,
    ContactRow,
    DomainRow,
    RegistryRecordRow,
)
from app.services.domain_discovery.constants import STRONG_SOURCES
from app.services.domain_discovery.views import EvidenceView, LinkView, RegistryView


def _link_view(link: CompanyDomainRow, domain: DomainRow) -> LinkView:
    return LinkView(
        link_id=link.id,
        domain_id=domain.id,
        fqdn=domain.fqdn,
        kind=link.kind,
        source=link.source,
        status=link.status,
        decided_by=link.decided_by,
        rule_version=link.rule_version,
        checked_at=link.checked_at,
        created_at=link.created_at,
        reasons=tuple(link.reasons),
        domain_is_shared=domain.is_shared,
    )


async def registry_contact_email_domains(session: AsyncSession, company_id: UUID) -> list[str]:
    # O corte no "@" é no SQL: a parte local nunca chega ao Python da T3.
    domain_part = func.split_part(ContactRow.normalized_value, "@", 2)
    stmt = (
        select(domain_part)
        .where(
            ContactRow.company_id == company_id,
            ContactRow.type == ContactType.EMAIL,
            ContactRow.origin == ContactOrigin.REGISTRY,
        )
        .distinct()
        .order_by(domain_part)
    )
    return list((await session.execute(stmt)).scalars().all())


async def registry_view(session: AsyncSession, cnpj: str) -> RegistryView | None:
    stmt = select(RegistryRecordRow).where(RegistryRecordRow.cnpj == cnpj)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        return None
    return RegistryView(
        email_domain=row.email_domain,
        email_domain_kind=row.email_domain_kind,
        email_domain_root_count=row.email_domain_root_count,
    )


async def known_links(session: AsyncSession, company_id: UUID) -> list[LinkView]:
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.source.in_(list(STRONG_SOURCES)),
        )
        .order_by(CompanyDomainRow.created_at, DomainRow.fqdn)
    )
    rows = (await session.execute(stmt)).all()
    return [_link_view(link, domain) for link, domain in rows]


async def link_view(
    session: AsyncSession, company_id: UUID, fqdn: str, kind: DomainLinkKind
) -> LinkView | None:
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(
            CompanyDomainRow.company_id == company_id,
            DomainRow.fqdn == fqdn,
            CompanyDomainRow.kind == kind,
        )
    )
    found = (await session.execute(stmt)).one_or_none()
    if found is None:
        return None
    link, domain = found
    return _link_view(link, domain)


async def has_new_signal(session: AsyncSession, company_id: UUID, *, since: datetime) -> bool:
    """R1 (D3-6): vínculo informado novo ou contato de e-mail do cadastro novo desde `since`."""
    link_stmt = (
        select(CompanyDomainRow.id)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status == DomainLinkStatus.CANDIDATE,
            CompanyDomainRow.decided_by.is_(None),
            CompanyDomainRow.source.in_([DomainSource.INFORMED, DomainSource.IMPORT_EMAIL]),
            CompanyDomainRow.created_at > since,
        )
        .limit(1)
    )
    if (await session.execute(link_stmt)).first() is not None:
        return True
    contact_stmt = (
        select(ContactRow.id)
        .where(
            ContactRow.company_id == company_id,
            ContactRow.type == ContactType.EMAIL,
            ContactRow.origin == ContactOrigin.REGISTRY,
            ContactRow.first_seen_at > since,
        )
        .limit(1)
    )
    return (await session.execute(contact_stmt)).first() is not None


async def root_confirmed_links(
    session: AsyncSession, cnpj_root: str, *, exclude_company_id: UUID
) -> list[LinkView]:
    stmt = (
        select(CompanyDomainRow, DomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .join(CompanyRow, CompanyRow.id == CompanyDomainRow.company_id)
        .where(
            CompanyRow.cnpj_root == cnpj_root,
            CompanyDomainRow.company_id != exclude_company_id,
            CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
        )
        .order_by(DomainRow.fqdn, CompanyDomainRow.created_at)
    )
    rows = (await session.execute(stmt)).all()
    return [_link_view(link, domain) for link, domain in rows]


async def link_status_summary(session: AsyncSession, company_id: UUID) -> tuple[bool, bool]:
    stmt = (
        select(CompanyDomainRow.status)
        .where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status.in_(
                [DomainLinkStatus.CONFIRMED, DomainLinkStatus.REVIEW_REQUIRED]
            ),
        )
        .distinct()
    )
    statuses = set((await session.execute(stmt)).scalars().all())
    return (
        DomainLinkStatus.CONFIRMED in statuses,
        DomainLinkStatus.REVIEW_REQUIRED in statuses,
    )


async def shared_among(session: AsyncSession, fqdns: Sequence[str]) -> set[str]:
    raise NotImplementedError("T3: shared_among")


async def rejected_fqdns(session: AsyncSession, company_id: UUID) -> set[str]:
    raise NotImplementedError("T3: rejected_fqdns")


async def matcher_eligible_links(
    session: AsyncSession, company_id: UUID, *, limit: int
) -> list[LinkView]:
    raise NotImplementedError("T3: matcher_eligible_links")


async def link_evidence(session: AsyncSession, link_id: UUID) -> list[EvidenceView]:
    raise NotImplementedError("T3: link_evidence")
