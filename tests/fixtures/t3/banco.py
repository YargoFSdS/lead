"""Consultas de leitura do banco para os steps da T3 (plano T3-02).

Só `select()` sobre `app.repositories.models`. Toda função async começa por `flush()` e
`expire_all()`: o que o handler gravou por outra sessão (mesma conexão) aparece na leitura.
Use com `run(...)`; `pick_link` é pura.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import Text, cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DomainLinkKind
from app.repositories.models import (
    Base,
    CompanyDomainEvidenceRow,
    CompanyDomainRow,
    DomainRow,
    EvidenceRow,
)


async def _renova(session: AsyncSession) -> None:
    await session.flush()
    session.expire_all()


async def links_of(
    session: AsyncSession, company_id: uuid.UUID, fqdn: str
) -> list[CompanyDomainRow]:
    """Vínculos da empresa com o FQDN, em qualquer tipo, estado ou origem."""
    await _renova(session)
    stmt = (
        select(CompanyDomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(CompanyDomainRow.company_id == company_id, DomainRow.fqdn == fqdn)
        .order_by(CompanyDomainRow.kind, CompanyDomainRow.created_at)
    )
    return list((await session.execute(stmt)).scalars().all())


def pick_link(links: Sequence[CompanyDomainRow]) -> CompanyDomainRow | None:
    """O vínculo `WEBSITE` quando há; senão o primeiro; `None` se a lista é vazia."""
    for link in links:
        if link.kind is DomainLinkKind.WEBSITE:
            return link
    return links[0] if links else None


async def evidence_of_link(session: AsyncSession, link_id: uuid.UUID) -> list[EvidenceRow]:
    """Evidências do vínculo, na ordem em que foram anexadas."""
    await _renova(session)
    stmt = (
        select(EvidenceRow)
        .join(CompanyDomainEvidenceRow, CompanyDomainEvidenceRow.evidence_id == EvidenceRow.id)
        .where(CompanyDomainEvidenceRow.company_domain_id == link_id)
        .order_by(CompanyDomainEvidenceRow.seq)
    )
    return list((await session.execute(stmt)).scalars().all())


async def domain_row(session: AsyncSession, fqdn: str) -> DomainRow | None:
    await _renova(session)
    return (
        await session.execute(select(DomainRow).where(DomainRow.fqdn == fqdn))
    ).scalar_one_or_none()


async def all_text(session: AsyncSession) -> str:
    """Todo texto gravado (colunas de texto de todas as tabelas), para checar vazamento."""
    await _renova(session)
    parts: list[str] = []
    for table in Base.metadata.sorted_tables:
        columns = [cast(column, Text) for column in table.columns]
        for row in (await session.execute(select(*columns))).all():
            parts.extend(str(value) for value in row if value is not None)
    return "\n".join(parts)
