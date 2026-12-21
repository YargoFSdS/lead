"""Repositório de domínios (spec 00 §5.7, `domains.py`; R16, R15).

`mark_shared` e `count_linked_roots` chegam na F0-28.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import normalize_fqdn, registrable_domain
from app.domain.enums import DnsStatus, MxStatus
from app.repositories.models import DomainRow


async def get_or_create_domain(session: AsyncSession, raw: str) -> DomainRow:
    fqdn = normalize_fqdn(raw)
    registrable = registrable_domain(raw) if fqdn is not None else None
    if fqdn is None or registrable is None:
        raise ValueError("invalid fqdn")
    await session.execute(
        insert(DomainRow)
        .values(id=uuid.uuid4(), fqdn=fqdn, registrable_domain=registrable)
        .on_conflict_do_nothing(index_elements=["fqdn"])
    )
    row = await get_domain_by_fqdn(session, fqdn)
    if row is None:  # pragma: no cover - o INSERT acima garante a linha
        raise RuntimeError("domain row missing after upsert")
    return row


async def get_domain_by_fqdn(session: AsyncSession, fqdn: str) -> DomainRow | None:
    return (
        await session.execute(
            select(DomainRow)
            .where(DomainRow.fqdn == fqdn)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def set_dns_result(
    session: AsyncSession,
    domain_id: UUID,
    *,
    dns_status: DnsStatus | None = None,
    mx_status: MxStatus | None = None,
    now: datetime,
) -> None:
    """Grava só os argumentos não nulos e `checked_at = now`."""
    values: dict[str, object] = {"checked_at": now}
    if dns_status is not None:
        values["dns_status"] = dns_status
    if mx_status is not None:
        values["mx_status"] = mx_status
    await session.execute(update(DomainRow).where(DomainRow.id == domain_id).values(**values))


async def set_catch_all(session: AsyncSession, domain_id: UUID, catch_all: bool | None) -> None:
    """`None` volta a desconhecido."""
    await session.execute(
        update(DomainRow).where(DomainRow.id == domain_id).values(catch_all=catch_all)
    )


async def mark_needs_js(session: AsyncSession, domain_id: UUID) -> None:
    await session.execute(update(DomainRow).where(DomainRow.id == domain_id).values(needs_js=True))


async def mark_crawled(session: AsyncSession, domain_id: UUID, *, now: datetime) -> None:
    await session.execute(update(DomainRow).where(DomainRow.id == domain_id).values(crawled_at=now))
