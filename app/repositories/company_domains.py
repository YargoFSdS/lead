"""Repositório de vínculos empresa-domínio (spec 00 §5.7, `company_domains.py`; R16).

`decide_link` aplica R26 (autoridade) e R34 (estado da empresa).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.constants import DECIDED_BY_AUTHORITY, DOMAIN_SOURCE_STRENGTH
from app.domain.enums import (
    CompanyDomainState,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
)
from app.repositories.companies import get_company, set_domain_state
from app.repositories.models import CompanyDomainEvidenceRow, CompanyDomainRow, EvidenceRow
from app.repositories.types import LinkDecision, LinkProposal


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


async def _has_new_evidence(session: AsyncSession, link: CompanyDomainRow) -> bool:
    """Evidência ligada ao vínculo com `captured_at` posterior ao `checked_at` da decisão atual."""
    if link.checked_at is None:
        return False
    return bool(
        await session.scalar(
            select(
                exists().where(
                    CompanyDomainEvidenceRow.company_domain_id == link.id,
                    CompanyDomainEvidenceRow.evidence_id == EvidenceRow.id,
                    EvidenceRow.captured_at > link.checked_at,
                )
            )
        )
    )


def _may_overwrite(link: CompanyDomainRow, data: LinkDecision) -> bool:
    if (
        data.decided_by == DecidedBy.LLM
        and link.decided_by == DecidedBy.RULE
        and link.status == DomainLinkStatus.REVIEW_REQUIRED
    ):
        return True  # exceção da zona cinzenta
    return DECIDED_BY_AUTHORITY[data.decided_by] >= DECIDED_BY_AUTHORITY[link.decided_by]


async def decide_link(session: AsyncSession, data: LinkDecision, *, now: datetime) -> bool:
    """Grava a decisão se a autoridade permite (R26); devolve se foi aplicada."""
    if data.status == DomainLinkStatus.CANDIDATE:
        raise ValueError("decision status cannot be CANDIDATE")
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
    found = await get_link(session, data.company_id, data.domain_id, data.kind)
    if found is None:  # pragma: no cover - o INSERT acima garante a linha
        raise RuntimeError("link row missing after insert")
    link = await get_link_by_id(session, found.id, for_update=True)
    if link is None:  # pragma: no cover
        raise RuntimeError("link row vanished")
    if (
        link.status == DomainLinkStatus.CONFIRMED
        and link.decided_by == DecidedBy.LLM
        and data.decided_by == DecidedBy.RULE
        and data.status != DomainLinkStatus.CONFIRMED
        and not await _has_new_evidence(session, link)
    ):
        return False
    if not _may_overwrite(link, data):
        return False
    left_confirmed = (
        link.status == DomainLinkStatus.CONFIRMED and data.status != DomainLinkStatus.CONFIRMED
    )
    values: dict[str, object] = {
        "status": data.status,
        "decided_by": data.decided_by,
        "inherited": data.inherited,
        "rule_version": data.rule_version,
        "confidence": data.confidence,
        "reasons": list(data.reasons),
        "checked_at": now,
        "updated_at": now,
    }
    if DOMAIN_SOURCE_STRENGTH[data.source] > DOMAIN_SOURCE_STRENGTH[link.source]:
        values["source"] = data.source
    await session.execute(
        update(CompanyDomainRow).where(CompanyDomainRow.id == link.id).values(**values)
    )
    if left_confirmed:
        await recompute_company_domain_state(session, data.company_id, now=now, force=True)
    return True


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
