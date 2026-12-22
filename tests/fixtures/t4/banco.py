"""Consultas de leitura do banco para os steps da etapa CONTACTS (T4-22).

Só `select()` sobre `app.repositories.models`. Toda função começa por `flush()` e
`expire_all()`: o que o handler gravou por outra sessão (mesma conexão) e o que o teste tem
pendente aparecem na leitura, e nenhuma linha devolvida fica com atributo vencido.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import ContactOrigin, ContactType
from app.repositories.models import (
    Base,
    ContactRow,
    DomainRow,
    EvidenceRow,
    ProviderUsageRow,
)


async def _renova(session: AsyncSession) -> None:
    await session.flush()
    session.expire_all()


async def dominio(session: AsyncSession, fqdn: str) -> DomainRow | None:
    await _renova(session)
    return (
        await session.execute(select(DomainRow).where(DomainRow.fqdn == fqdn))
    ).scalar_one_or_none()


async def contatos_do_dominio(session: AsyncSession, fqdn: str) -> list[ContactRow]:
    await _renova(session)
    stmt = (
        select(ContactRow)
        .join(DomainRow, DomainRow.id == ContactRow.domain_id)
        .where(DomainRow.fqdn == fqdn)
        .order_by(ContactRow.type, ContactRow.normalized_value)
    )
    return list((await session.execute(stmt)).scalars().all())


async def contato(
    session: AsyncSession,
    tipo: ContactType,
    valor: str,
    *,
    domain_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
) -> ContactRow | None:
    """Primeiro contato de `(tipo, valor)`, filtrado por domínio e/ou empresa quando dados."""
    await _renova(session)
    stmt = select(ContactRow).where(ContactRow.type == tipo, ContactRow.normalized_value == valor)
    if domain_id is not None:
        stmt = stmt.where(ContactRow.domain_id == domain_id)
    if company_id is not None:
        stmt = stmt.where(ContactRow.company_id == company_id)
    return (await session.execute(stmt.order_by(ContactRow.id).limit(1))).scalar_one_or_none()


async def contato_por_id(session: AsyncSession, contact_id: uuid.UUID) -> ContactRow:
    await _renova(session)
    row = await session.get(ContactRow, contact_id)
    assert row is not None, "o contato guardado pelo step anterior sumiu"
    return row


async def evidencia_do_contato(session: AsyncSession, contact_id: uuid.UUID) -> EvidenceRow | None:
    row = await contato_por_id(session, contact_id)
    if row.evidence_id is None:
        return None
    return await session.get(EvidenceRow, row.evidence_id)


async def conta_contatos(session: AsyncSession, fqdn: str) -> int:
    await _renova(session)
    stmt = (
        select(func.count())
        .select_from(ContactRow)
        .join(DomainRow, DomainRow.id == ContactRow.domain_id)
        .where(DomainRow.fqdn == fqdn)
    )
    return int(await session.scalar(stmt) or 0)


async def conta_evidencias(session: AsyncSession, fqdn: str) -> int:
    await _renova(session)
    stmt = (
        select(func.count())
        .select_from(EvidenceRow)
        .join(DomainRow, DomainRow.id == EvidenceRow.domain_id)
        .where(DomainRow.fqdn == fqdn)
    )
    return int(await session.scalar(stmt) or 0)


async def todo_texto(session: AsyncSession) -> str:
    """Todas as colunas de todas as tabelas, convertidas a texto e coladas."""
    await _renova(session)
    partes: list[str] = []
    for tabela in Base.metadata.sorted_tables:
        colunas: list[Any] = [cast(coluna, Text) for coluna in tabela.columns]
        for linha in (await session.execute(select(*colunas))).all():
            partes.extend(str(valor) for valor in linha if valor is not None)
    return "\n".join(partes)


async def contatos_site(session: AsyncSession) -> list[ContactRow]:
    """Todo contato de origem SITE, de qualquer domínio."""
    await _renova(session)
    stmt = select(ContactRow).where(ContactRow.origin == ContactOrigin.SITE)
    return list((await session.execute(stmt)).scalars().all())


async def contatos_do_valor(
    session: AsyncSession, tipo: ContactType, valor: str
) -> list[ContactRow]:
    await _renova(session)
    stmt = select(ContactRow).where(ContactRow.type == tipo, ContactRow.normalized_value == valor)
    return list((await session.execute(stmt)).scalars().all())


async def evidencias(session: AsyncSession) -> list[EvidenceRow]:
    await _renova(session)
    return list((await session.execute(select(EvidenceRow))).scalars().all())


async def conta_provider_usage(session: AsyncSession) -> int:
    await _renova(session)
    return int(await session.scalar(select(func.count()).select_from(ProviderUsageRow)) or 0)
