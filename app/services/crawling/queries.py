"""Leituras próprias da etapa CONTACTS (esqueleto da T4-19; implementação na T4-37 e T4-40).

Só `select` sobre `app.repositories.models`; nenhuma escrita fora de `app/repositories/`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import ContactOrigin, ContactType, DomainLinkStatus
from app.repositories.models import CompanyDomainRow, ContactRow, DomainRow


@dataclass(frozen=True, slots=True)
class DomainTarget:
    domain_id: UUID
    fqdn: str


@dataclass(frozen=True, slots=True)
class Eligible:
    # confirmed = domínios distintos com vínculo CONFIRMED da empresa (inclui compartilhados);
    # targets = os não compartilhados, por fqdn, no máximo `limit`.
    confirmed: int
    targets: tuple[DomainTarget, ...]


async def eligible_domains(session: AsyncSession, company_id: UUID, *, limit: int) -> Eligible:
    """Vínculos CONFIRMED da empresa (qualquer `kind`), por domínio distinto (R34)."""
    confirmed_count = await session.scalar(
        select(func.count(func.distinct(CompanyDomainRow.domain_id))).where(
            CompanyDomainRow.company_id == company_id,
            CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
        )
    )
    rows = (
        await session.execute(
            select(DomainRow.id, DomainRow.fqdn)
            .join(CompanyDomainRow, CompanyDomainRow.domain_id == DomainRow.id)
            .where(
                CompanyDomainRow.company_id == company_id,
                CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
                DomainRow.is_shared.is_(False),
            )
            .distinct()
            .order_by(DomainRow.fqdn, DomainRow.id)
            .limit(limit)
        )
    ).all()
    targets = tuple(DomainTarget(domain_id=row.id, fqdn=row.fqdn) for row in rows)
    return Eligible(confirmed=int(confirmed_count or 0), targets=targets)


async def get_crawled_at(session: AsyncSession, domain_id: UUID) -> datetime | None:
    """`crawled_at` do domínio; nulo se nunca foi rastreado (ou se não existe)."""
    return await session.scalar(select(DomainRow.crawled_at).where(DomainRow.id == domain_id))


async def site_contact_keys(session: AsyncSession, domain_id: UUID) -> set[tuple[ContactType, str]]:
    """Contatos `SITE` do domínio; os `IMPORT`/`REGISTRY` da empresa ficam de fora."""
    rows = (
        await session.execute(
            select(ContactRow.type, ContactRow.normalized_value).where(
                ContactRow.domain_id == domain_id,
                ContactRow.origin == ContactOrigin.SITE,
            )
        )
    ).all()
    return {(row.type, row.normalized_value) for row in rows}
