"""Repositório da lista de supressão (spec 00 §5.7, `suppression.py`; R17).

Guarda só o `value_hash`; o valor em claro não é gravado, logado nem posto em exceção.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, exists, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.hashing import sha256_hex, value_hash
from app.domain.enums import ContactType, SuppressionReason
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    ContactCheckRow,
    ContactRow,
    EvidenceRow,
    SuppressionRow,
)
from app.repositories.types import SuppressionOutcome

REDACTED = "[suprimido]"
_SEP = r"[\s().\-]*"


def _phone_patterns(normalized_value: str) -> list[re.Pattern[str]]:
    """Padrões do E.164 e do número nacional; a ordem (mais longo primeiro) importa."""
    full = re.sub(r"\D", "", normalized_value)
    forms = [full]
    if full.startswith("55") and len(full) > 2:
        forms.append(full[2:])
    return [re.compile(r"(?<!\d)\+?\(?" + _SEP.join(digits) + r"(?!\d)") for digits in forms]


def redact_excerpt(contact_type: ContactType, normalized_value: str, excerpt: str) -> str:
    """Troca toda ocorrência do valor por `[suprimido]` (e-mail sem caixa; telefone por dígitos)."""
    if contact_type == ContactType.EMAIL:
        return re.sub(re.escape(normalized_value), REDACTED, excerpt, flags=re.IGNORECASE)
    for pattern in _phone_patterns(normalized_value):
        excerpt = pattern.sub(REDACTED, excerpt)
    return excerpt


async def add_suppression(
    session: AsyncSession,
    *,
    contact_type: ContactType,
    normalized_value: str,
    reason: SuppressionReason,
    pepper: bytes,
    now: datetime,
) -> SuppressionOutcome:
    """Suprime o valor e apaga ou redige tudo que o guarda (R17), na transação do chamador."""
    digest = value_hash(normalized_value, pepper)
    inserted = await session.execute(
        insert(SuppressionRow)
        .values(type=contact_type, value_hash=digest, reason=reason, created_at=now)
        .on_conflict_do_nothing()
        .returning(SuppressionRow.value_hash)
    )
    created = inserted.first() is not None

    removed = await session.execute(
        delete(ContactRow)
        .where(ContactRow.type == contact_type, ContactRow.value_hash == digest)
        .returning(ContactRow.evidence_id)
    )
    rows = removed.all()
    evidence_ids: set[UUID] = {row[0] for row in rows if row[0] is not None}

    checks = await session.execute(
        delete(ContactCheckRow)
        .where(ContactCheckRow.type == contact_type, ContactCheckRow.value_hash == digest)
        .returning(ContactCheckRow.value_hash)
    )
    checks_deleted = len(checks.all())

    evidence_deleted = 0
    evidence_redacted = 0
    for evidence_id in sorted(evidence_ids):
        in_use = await session.scalar(
            select(
                exists().where(ContactRow.evidence_id == evidence_id)
                | exists().where(CompanyDomainEvidenceRow.evidence_id == evidence_id)
            )
        )
        if not in_use:
            await session.execute(delete(EvidenceRow).where(EvidenceRow.id == evidence_id))
            evidence_deleted += 1
            continue
        evidence = (
            await session.execute(
                select(EvidenceRow)
                .where(EvidenceRow.id == evidence_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        excerpt = redact_excerpt(contact_type, normalized_value, evidence.excerpt)
        await session.execute(
            update(EvidenceRow)
            .where(EvidenceRow.id == evidence_id)
            .values(
                excerpt=excerpt,
                content_hash=sha256_hex(f"{evidence.kind.value}|{evidence.source_url}|{excerpt}"),
            )
        )
        evidence_redacted += 1

    return SuppressionOutcome(
        created=created,
        contacts_deleted=len(rows),
        checks_deleted=checks_deleted,
        evidence_deleted=evidence_deleted,
        evidence_redacted=evidence_redacted,
    )


async def suppressed_hashes(
    session: AsyncSession, contact_type: ContactType, hashes: Sequence[str]
) -> set[str]:
    """Subconjunto de `hashes` que está na lista, para o tipo dado."""
    if not hashes:
        return set()
    found = await session.execute(
        select(SuppressionRow.value_hash).where(
            SuppressionRow.type == contact_type, SuppressionRow.value_hash.in_(set(hashes))
        )
    )
    return {row[0] for row in found.all()}
