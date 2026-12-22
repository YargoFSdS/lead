"""Leituras próprias da etapa CONTACTS (esqueleto da T4-19; implementação na T4-37 e T4-40).

Só `select` sobre `app.repositories.models`; nenhuma escrita fora de `app/repositories/`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import ContactType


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
    raise NotImplementedError("T4: eligible_domains")


async def get_crawled_at(session: AsyncSession, domain_id: UUID) -> datetime | None:
    raise NotImplementedError("T4: get_crawled_at")


async def site_contact_keys(session: AsyncSession, domain_id: UUID) -> set[tuple[ContactType, str]]:
    raise NotImplementedError("T4: site_contact_keys")
