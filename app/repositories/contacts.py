"""Repositório de contatos e verificações (spec 00 §5.7, `contacts.py`; R16, R17).

Nenhum valor de contato entra em mensagem de exceção ou log.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import cast
from uuid import UUID

from sqlalchemy import and_, case, exists, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.hashing import value_hash
from app.core.usage import MetadataValue, validate_metadata
from app.domain.constants import PROVIDER_LOCAL
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    Department,
    DomainLinkStatus,
    EmailCheckStatus,
    PhoneCheckStatus,
)
from app.repositories.models import (
    CompanyDomainRow,
    ContactCheckRow,
    ContactRow,
    EvidenceRow,
    SuppressionRow,
)
from app.repositories.suppression import lock_value, scrub_evidence, value_patterns
from app.repositories.types import ContactCheckUpsert, ContactUpsert

_COMPANY_OWNED = (ContactOrigin.IMPORT, ContactOrigin.REGISTRY)


def _validate_owner(data: ContactUpsert) -> None:
    if data.origin in _COMPANY_OWNED:
        ok = data.company_id is not None and data.domain_id is None
    else:
        ok = data.domain_id is not None and data.company_id is None
    if not ok:
        raise ValueError(f"dono inconsistente com a origem {data.origin.value}")


async def _is_suppressed(session: AsyncSession, contact_type: ContactType, digest: str) -> bool:
    return bool(
        await session.scalar(
            select(
                exists().where(
                    SuppressionRow.type == contact_type, SuppressionRow.value_hash == digest
                )
            )
        )
    )


async def _scrub_suppressed_evidence(session: AsyncSession, data: ContactUpsert) -> None:
    """Valor suprimido que chega com evidência: o trecho dela vira `[suprimido]` agora (R17)."""
    evidence = (
        await session.execute(
            select(EvidenceRow)
            .where(EvidenceRow.id == data.evidence_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if evidence is not None:
        await scrub_evidence(
            session, evidence, value_patterns(data.type, data.normalized_value), force=True
        )


async def upsert_contact(
    session: AsyncSession, data: ContactUpsert, *, pepper: bytes, now: datetime
) -> UUID | None:
    """Grava ou atualiza o contato; `None` se o valor está suprimido (R17)."""
    _validate_owner(data)
    digest = value_hash(data.normalized_value, pepper)
    await lock_value(session, data.type, digest, shared=True)
    if await _is_suppressed(session, data.type, digest):
        if data.evidence_id is not None:
            await _scrub_suppressed_evidence(session, data)
        return None
    stmt = insert(ContactRow).values(
        id=uuid.uuid4(),
        company_id=data.company_id,
        domain_id=data.domain_id,
        type=data.type,
        normalized_value=data.normalized_value,
        value_hash=digest,
        department=data.department,
        department_confidence=data.department_confidence,
        rule_id=data.rule_id,
        origin=data.origin,
        looks_personal=data.looks_personal,
        deobfuscated=data.deobfuscated,
        evidence_id=data.evidence_id,
        first_seen_at=now,
        last_seen_at=now,
    )
    new = stmt.excluded
    replace = or_(
        ContactRow.department == Department.UNKNOWN,
        new.department_confidence > ContactRow.department_confidence,
    )
    upsert = stmt.on_conflict_do_update(
        index_elements=(
            [ContactRow.company_id, ContactRow.type, ContactRow.normalized_value]
            if data.company_id is not None
            else [ContactRow.domain_id, ContactRow.type, ContactRow.normalized_value]
        ),
        index_where=(
            ContactRow.company_id.is_not(None)
            if data.company_id is not None
            else ContactRow.domain_id.is_not(None)
        ),
        set_={
            "last_seen_at": new.last_seen_at,
            "department": case((replace, new.department), else_=ContactRow.department),
            "department_confidence": case(
                (replace, new.department_confidence), else_=ContactRow.department_confidence
            ),
            "rule_id": case((replace, new.rule_id), else_=ContactRow.rule_id),
            "evidence_id": case(
                (ContactRow.evidence_id.is_(None), new.evidence_id), else_=ContactRow.evidence_id
            ),
            "looks_personal": or_(ContactRow.looks_personal, new.looks_personal),
            "deobfuscated": and_(ContactRow.deobfuscated, new.deobfuscated),
        },
    ).returning(ContactRow.id)
    return (await session.execute(upsert)).scalar_one()


def _metadata(data: ContactCheckUpsert) -> dict[str, MetadataValue]:
    return cast("dict[str, MetadataValue]", data.metadata_minimized)


def _validate_check(data: ContactCheckUpsert) -> None:
    status_type = EmailCheckStatus if data.type == ContactType.EMAIL else PhoneCheckStatus
    if not isinstance(data.status, status_type):
        raise ValueError(f"status incompatível com o tipo {data.type.value}")
    if data.type == ContactType.EMAIL and data.line_type is not None:
        raise ValueError("line_type só vale para telefone")
    validate_metadata(_metadata(data))


async def upsert_contact_check(
    session: AsyncSession, data: ContactCheckUpsert, *, pepper: bytes, now: datetime
) -> bool:
    """Grava a verificação; resultado pago vigente não é rebaixado por `local` (R16).

    Valor suprimido não grava (`False`); `metadata_minimized` segue as regras de `Charge.report`.
    """
    _validate_check(data)
    digest = value_hash(data.normalized_value, pepper)
    await lock_value(session, data.type, digest, shared=True)
    if await _is_suppressed(session, data.type, digest):
        return False
    stmt = insert(ContactCheckRow).values(
        type=data.type,
        value_hash=digest,
        status=data.status.value,
        line_type=data.line_type,
        provider=data.provider,
        checked_at=now,
        expires_at=data.expires_at,
        metadata_minimized={
            k: str(v) if isinstance(v, Decimal) else v for k, v in _metadata(data).items()
        },
    )
    new = stmt.excluded
    guard = None
    if data.provider == PROVIDER_LOCAL:
        guard = or_(
            ContactCheckRow.provider == PROVIDER_LOCAL,
            and_(ContactCheckRow.expires_at.is_not(None), ContactCheckRow.expires_at <= now),
        )
    upsert = stmt.on_conflict_do_update(
        index_elements=[ContactCheckRow.type, ContactCheckRow.value_hash],
        set_={
            "status": new.status,
            "line_type": new.line_type,
            "provider": new.provider,
            "checked_at": new.checked_at,
            "expires_at": new.expires_at,
            "metadata_minimized": new.metadata_minimized,
        },
        where=guard,
    ).returning(ContactCheckRow.value_hash)
    return (await session.execute(upsert)).first() is not None


async def get_contact_check(
    session: AsyncSession, contact_type: ContactType, value_hash: str
) -> ContactCheckRow | None:
    return (
        await session.execute(
            select(ContactCheckRow)
            .where(ContactCheckRow.type == contact_type, ContactCheckRow.value_hash == value_hash)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def get_contact_checks(
    session: AsyncSession, keys: Sequence[tuple[ContactType, str]]
) -> dict[tuple[ContactType, str], ContactCheckRow]:
    """Leitura em lote; chave sem linha fica fora do dicionário."""
    if not keys:
        return {}
    rows = (
        (
            await session.execute(
                select(ContactCheckRow)
                .where(
                    or_(
                        *(
                            and_(ContactCheckRow.type == t, ContactCheckRow.value_hash == h)
                            for t, h in set(keys)
                        )
                    )
                )
                .execution_options(populate_existing=True)
            )
        )
        .scalars()
        .all()
    )
    return {(r.type, r.value_hash): r for r in rows}


async def list_contacts_for_validation(session: AsyncSession, company_id: UUID) -> list[ContactRow]:
    """Contatos da empresa mais os de domínio com vínculo `CONFIRMED`, por `(type, valor)`."""
    confirmed_domain = exists().where(
        CompanyDomainRow.domain_id == ContactRow.domain_id,
        CompanyDomainRow.company_id == company_id,
        CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
    )
    stmt = (
        select(ContactRow)
        .where(or_(ContactRow.company_id == company_id, confirmed_domain))
        .order_by(ContactRow.type, ContactRow.normalized_value, ContactRow.id)
        .execution_options(populate_existing=True)
    )
    return list((await session.execute(stmt)).scalars().all())
