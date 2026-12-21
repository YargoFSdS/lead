"""Repositório de vínculos empresa-domínio (spec 00 §5.7, `company_domains.py`; R16).

`decide_link` aplica R26 (autoridade) e R34 (estado da empresa).
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, func, select, update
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
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    CompanyDomainRow,
    CompanyRow,
    DomainRow,
    EvidenceRow,
)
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


_REASON_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,39}(:[A-Za-z0-9_.-]{1,253})?")
_REASONS_MAX_ITEMS = 10
_HUMAN_REASON_MAX_CHARS = 500
_DOMAIN_SHARED = "DOMAIN_SHARED"


def _validate_reasons(data: LinkDecision) -> None:
    """Formato de `reasons` por autor (ADR-0007, D7); `ValueError` fixo, sem ecoar o item."""
    reasons = data.reasons
    if len(reasons) > _REASONS_MAX_ITEMS or not all(isinstance(r, str) for r in reasons):
        raise ValueError("invalid reasons")
    if data.decided_by == DecidedBy.HUMAN:
        for item in reasons:
            if not 1 <= len(item) <= _HUMAN_REASON_MAX_CHARS or any(
                unicodedata.category(c) == "Cc" for c in item
            ):
                raise ValueError("invalid reasons")
    elif not all(_REASON_CODE.fullmatch(item) for item in reasons):
        raise ValueError("invalid reasons")


async def _has_new_evidence(session: AsyncSession, link: CompanyDomainRow) -> bool:
    """Ligação deste vínculo criada depois da última decisão (`seq`, não relógio; ADR-0007, D5)."""
    return bool(
        await session.scalar(
            select(
                exists().where(
                    CompanyDomainEvidenceRow.company_domain_id == link.id,
                    CompanyDomainEvidenceRow.seq > (link.evidence_seq_at_decision or 0),
                )
            )
        )
    )


def _llm_may_decide(link: CompanyDomainRow | None) -> bool:
    """O LLM nunca cria vínculo e só decide na zona cinzenta ou sobre decisão própria (D2)."""
    if link is None:
        return False
    if link.decided_by == DecidedBy.LLM:
        return True
    return (
        link.status == DomainLinkStatus.REVIEW_REQUIRED
        and link.decided_by == DecidedBy.RULE
        and _DOMAIN_SHARED not in link.reasons
    )


async def _lock_link(session: AsyncSession, data: LinkDecision) -> CompanyDomainRow | None:
    return (
        await session.execute(
            select(CompanyDomainRow)
            .where(
                CompanyDomainRow.company_id == data.company_id,
                CompanyDomainRow.domain_id == data.domain_id,
                CompanyDomainRow.kind == data.kind,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def decide_link(session: AsyncSession, data: LinkDecision, *, now: datetime) -> bool:
    """Grava a decisão se a autoridade permite (R26, ADR-0007); devolve se foi aplicada.

    Ordem: validação, travas (empresa, domínio, vínculo), domínio compartilhado, restrição do
    LLM, guarda do confirmado por IA, autoridade, gravação, invariante R34.
    """
    if data.status == DomainLinkStatus.CANDIDATE:
        raise ValueError("decision status cannot be CANDIDATE")
    _validate_reasons(data)
    await session.execute(
        select(CompanyRow.id).where(CompanyRow.id == data.company_id).with_for_update()
    )
    is_shared = bool(
        await session.scalar(
            select(DomainRow.is_shared)
            .where(DomainRow.id == data.domain_id)
            .with_for_update(read=True)
        )
    )
    link = await _lock_link(session, data)
    if (
        is_shared
        and data.status == DomainLinkStatus.CONFIRMED
        and data.decided_by != DecidedBy.HUMAN
    ):
        return False
    if data.decided_by == DecidedBy.LLM:
        if not _llm_may_decide(link):
            return False
    else:
        if (
            link is not None
            and link.status == DomainLinkStatus.CONFIRMED
            and link.decided_by == DecidedBy.LLM
            and data.decided_by == DecidedBy.RULE
            and data.status != DomainLinkStatus.CONFIRMED
            and not await _has_new_evidence(session, link)
        ):
            return False
        if (
            link is not None
            and link.decided_by is not None
            and DECIDED_BY_AUTHORITY[data.decided_by] < DECIDED_BY_AUTHORITY[link.decided_by]
        ):
            return False
    if link is None:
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
        link = await _lock_link(session, data)
        if link is None:  # pragma: no cover - o INSERT acima garante a linha
            raise RuntimeError("link row missing after insert")
    left_confirmed = (
        link.status == DomainLinkStatus.CONFIRMED and data.status != DomainLinkStatus.CONFIRMED
    )
    reasons = list(data.reasons)
    if is_shared and _DOMAIN_SHARED in link.reasons and _DOMAIN_SHARED not in reasons:
        reasons.append(_DOMAIN_SHARED)
    seq_at_decision = await session.scalar(
        select(func.coalesce(func.max(CompanyDomainEvidenceRow.seq), 0)).where(
            CompanyDomainEvidenceRow.company_domain_id == link.id
        )
    )
    values: dict[str, object] = {
        "status": data.status,
        "decided_by": data.decided_by,
        "inherited": data.inherited,
        "rule_version": data.rule_version,
        "confidence": data.confidence,
        "reasons": reasons,
        "checked_at": now,
        "evidence_seq_at_decision": seq_at_decision,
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
    """Liga evidências ao vínculo; recusa a de outro domínio ou empresa, sem ecoar (D4)."""
    if not evidence_ids:
        return
    link = await get_link_by_id(session, company_domain_id)
    rows = (
        await session.execute(
            select(EvidenceRow.id, EvidenceRow.domain_id, EvidenceRow.company_id).where(
                EvidenceRow.id.in_(set(evidence_ids))
            )
        )
    ).all()
    if (
        link is None
        or len(rows) != len(set(evidence_ids))
        or any(
            r.domain_id != link.domain_id
            or (r.company_id is not None and r.company_id != link.company_id)
            for r in rows
        )
    ):
        raise ValueError("evidence does not belong to link")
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
    """Estado da empresa a partir dos vínculos (qualquer `kind`); devolve o estado resultante.

    Trava a empresa antes de ler os vínculos (ADR-0007, D3).
    """
    await session.execute(
        select(CompanyRow.id).where(CompanyRow.id == company_id).with_for_update()
    )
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
