"""Leituras da T2 no banco (spec 02 Parte I, R19, R20 e R12).

Só `select()` sobre os modelos. Nenhuma escrita, nenhum log. A sessão é de quem chama.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import ContactOrigin, ContactType
from app.repositories.models import CompanyRow, ContactRow, DomainRow, RegistryRecordRow

IMPORTED_PAGE_SIZE = 50_000


async def load_imported_cnpjs(
    session: AsyncSession, *, page_size: int = IMPORTED_PAGE_SIZE
) -> set[str]:
    """CNPJs de `companies`, lidos em páginas por chave (sem `OFFSET`)."""
    wanted: set[str] = set()
    last: str | None = None
    while True:
        stmt = select(CompanyRow.cnpj).order_by(CompanyRow.cnpj).limit(page_size)
        if last is not None:
            stmt = stmt.where(CompanyRow.cnpj > last)
        page = list((await session.scalars(stmt)).all())
        wanted.update(page)
        if len(page) < page_size:
            return wanted
        last = page[-1]


async def last_load_at(session: AsyncSession) -> datetime | None:
    """Data da última carga do cadastro (`max(loaded_at)`); `None` sem registro."""
    return await session.scalar(select(func.max(RegistryRecordRow.loaded_at)))


async def shared_domain_fqdns(session: AsyncSession) -> frozenset[str]:
    """FQDNs de `domains` já marcados como compartilhados (R20)."""
    result = await session.scalars(select(DomainRow.fqdn).where(DomainRow.is_shared.is_(True)))
    return frozenset(result.all())


async def count_registry_contacts(
    session: AsyncSession, company_id: UUID
) -> dict[ContactType, int]:
    """Contatos de origem `REGISTRY` da empresa, por tipo; tipo sem contato não entra (R12)."""
    result = await session.execute(
        select(ContactRow.type, func.count())
        .where(
            ContactRow.company_id == company_id,
            ContactRow.origin == ContactOrigin.REGISTRY,
        )
        .group_by(ContactRow.type)
    )
    return {contact_type: int(total) for contact_type, total in result.all()}
