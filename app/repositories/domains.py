"""Repositório de domínios (spec 00 §5.7, `domains.py`; R16, R15)."""

from __future__ import annotations

import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import normalize_fqdn, registrable_domain
from app.domain.enums import DecidedBy, DnsStatus, DomainLinkStatus, MxStatus, SharedReason
from app.repositories.company_domains import recompute_company_domain_state
from app.repositories.models import CompanyDomainRow, CompanyRow, DomainRow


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


async def mark_shared(
    session: AsyncSession, domain_id: UUID, reason: SharedReason, *, now: datetime
) -> list[UUID]:
    """Marca o domínio como compartilhado e rebaixa vínculos confirmados não humanos (R16).

    Travas (ADR-0007, D3), respeitando a ordem de `decide_link` (empresa antes do domínio):
    empresas ligadas ao domínio em ordem de `id`; `UPDATE` do domínio (espera as decisões em
    andamento); releitura dos vínculos `CONFIRMED`; empresa nova da releitura travada ao fim.
    """
    company_ids = sorted(
        (
            await session.execute(
                select(CompanyDomainRow.company_id)
                .where(CompanyDomainRow.domain_id == domain_id)
                .distinct()
            )
        )
        .scalars()
        .all()
    )
    locked: set[UUID] = set()
    await _lock_companies(session, company_ids, locked)
    updated = await session.execute(
        update(DomainRow)
        .where(DomainRow.id == domain_id, DomainRow.is_shared.is_(False))
        .values(is_shared=True, shared_reason=reason)
        .returning(DomainRow.id)
    )
    if updated.first() is None:
        if await session.scalar(select(DomainRow.id).where(DomainRow.id == domain_id)) is None:
            raise ValueError("domain not found")
        return []
    links = (
        (
            await session.execute(
                select(CompanyDomainRow)
                .where(
                    CompanyDomainRow.domain_id == domain_id,
                    CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
                    CompanyDomainRow.decided_by != DecidedBy.HUMAN,
                )
                .order_by(CompanyDomainRow.company_id, CompanyDomainRow.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    affected = sorted({link.company_id for link in links})
    await _lock_companies(session, affected, locked)
    for link in links:
        reasons = list(link.reasons)
        if "DOMAIN_SHARED" not in reasons:
            reasons.append("DOMAIN_SHARED")
        await session.execute(
            update(CompanyDomainRow)
            .where(CompanyDomainRow.id == link.id)
            .values(status=DomainLinkStatus.REVIEW_REQUIRED, reasons=reasons, updated_at=now)
        )
    for company_id in affected:
        await recompute_company_domain_state(session, company_id, now=now, force=True)
    return affected


async def _lock_companies(session: AsyncSession, ids: list[UUID], locked: set[UUID]) -> None:
    """Trava, em ordem de `id`, as empresas ainda não travadas nesta chamada."""
    todo = [i for i in ids if i not in locked]
    if todo:
        await session.execute(
            select(CompanyRow.id)
            .where(CompanyRow.id.in_(todo))
            .order_by(CompanyRow.id)
            .with_for_update()
        )
        locked.update(todo)


async def count_linked_roots(session: AsyncSession, domain_id: UUID) -> int:
    """`cnpj_root` distintos entre as empresas com vínculo não `REJECTED` ao domínio."""
    stmt = (
        select(func.count(func.distinct(CompanyRow.cnpj_root)))
        .select_from(CompanyDomainRow)
        .join(CompanyRow, CompanyRow.id == CompanyDomainRow.company_id)
        .where(
            CompanyDomainRow.domain_id == domain_id,
            CompanyDomainRow.status != DomainLinkStatus.REJECTED,
        )
    )
    return int(await session.scalar(stmt) or 0)
