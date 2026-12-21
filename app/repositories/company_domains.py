"""Repositório de vínculos empresa-domínio (spec 00 §5.7, `company_domains.py`; R16).

`decide_link` chega na F0-28.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.constants import DOMAIN_SOURCE_STRENGTH
from app.domain.enums import CompanyDomainState, DomainLinkKind, DomainLinkStatus
from app.repositories.companies import get_company, set_domain_state
from app.repositories.models import CompanyDomainEvidenceRow, CompanyDomainRow
from app.repositories.types import LinkProposal


async def propose_link(session: AsyncSession, data: LinkProposal, *, now: datetime) -> UUID:
    """Cria o candidato; vínculo existente só troca `source`, e só se a nova for mais forte."""
    await session.execute(
        insert(CompanyDomainRow)
        .values(
            id=uuid.uuid4(),
            company_id=data.company_id,
            domain_id=data.domain_id,
            kind=data.kind,
            status=DomainLinkStatus.CANDIDATE,
            source=data.source,
            decided_by=None,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["company_id", "domain_id", "kind"])
    )
    link = await get_link(session, data.company_id, data.domain_id, data.kind)
    if link is None:  # pragma: no cover - o INSERT acima garante a linha
        raise RuntimeError("link row missing after insert")
    if DOMAIN_SOURCE_STRENGTH[data.source] > DOMAIN_SOURCE_STRENGTH[link.source]:
        await session.execute(
            update(CompanyDomainRow)
            .where(CompanyDomainRow.id == link.id)
            .values(source=data.source, updated_at=now)
        )
    return link.id


async def attach_evidence(
    session: AsyncSession, company_domain_id: UUID, evidence_ids: Sequence[UUID]
) -> None:
    if not evidence_ids:
        return
    await session.execute(
        insert(CompanyDomainEvidenceRow)
        .values([{"company_domain_id": company_domain_id, "evidence_id": e} for e in evidence_ids])
        .on_conflict_do_nothing()
    )


async def get_link(
    session: AsyncSession, company_id: UUID, domain_id: UUID, kind: DomainLinkKind
) -> CompanyDomainRow | None:
    return (
        await session.execute(
            select(CompanyDomainRow)
            .where(
                CompanyDomainRow.company_id == company_id,
                CompanyDomainRow.domain_id == domain_id,
                CompanyDomainRow.kind == kind,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def get_link_by_id(
    session: AsyncSession, company_domain_id: UUID, *, for_update: bool = False
) -> CompanyDomainRow | None:
    stmt = (
        select(CompanyDomainRow)
        .where(CompanyDomainRow.id == company_domain_id)
        .execution_options(populate_existing=True)
    )
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def recompute_company_domain_state(
    session: AsyncSession, company_id: UUID, *, now: datetime, force: bool = False
) -> CompanyDomainState:
    """Estado da empresa a partir dos vínculos (qualquer `kind`); devolve o estado resultante."""
    statuses = set(
        (
            await session.execute(
                select(CompanyDomainRow.status).where(CompanyDomainRow.company_id == company_id)
            )
        )
        .scalars()
        .all()
    )
    company = await get_company(session, company_id)
    if company is None:
        raise ValueError("company not found")
    if DomainLinkStatus.CONFIRMED in statuses:
        target = CompanyDomainState.CONFIRMED
    elif DomainLinkStatus.REVIEW_REQUIRED in statuses:
        target = CompanyDomainState.REVIEW_REQUIRED
    elif not force:
        return company.domain_state
    elif company.last_search_at is None:
        target = CompanyDomainState.FREE_EXHAUSTED
    else:
        target = CompanyDomainState.NOT_FOUND
    await set_domain_state(session, company_id, target, now=now, force=force)
    refreshed = await get_company(session, company_id)
    return refreshed.domain_state if refreshed is not None else target
