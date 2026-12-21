"""Repositório de evidências (spec 00 §5.7, `evidence.py`; R16)."""

from __future__ import annotations

import uuid
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.hashing import sha256_hex
from app.domain.constants import EVIDENCE_EXCERPT_MAX_CHARS
from app.repositories.models import EvidenceRow
from app.repositories.types import EvidenceCreate


async def add_evidence(session: AsyncSession, data: EvidenceCreate) -> UUID:
    """Grava a evidência; a mesma `(domain_id, company_id, content_hash)` devolve o `id` antigo."""
    if len(data.excerpt) > EVIDENCE_EXCERPT_MAX_CHARS:
        raise ValueError(f"excerpt acima de {EVIDENCE_EXCERPT_MAX_CHARS} caracteres")
    content_hash = sha256_hex(f"{data.kind.value}|{data.source_url}|{data.excerpt}")
    company_match = (
        EvidenceRow.company_id.is_(None)
        if data.company_id is None
        else EvidenceRow.company_id == data.company_id
    )
    existing = select(EvidenceRow.id).where(
        EvidenceRow.domain_id == data.domain_id,
        company_match,
        EvidenceRow.content_hash == content_hash,
    )
    found = (await session.execute(existing)).scalar_one_or_none()
    if found is not None:
        return found
    new_id = uuid.uuid4()
    await session.execute(
        insert(EvidenceRow)
        .values(
            id=new_id,
            domain_id=data.domain_id,
            company_id=data.company_id,
            source_type=data.source_type,
            kind=data.kind,
            source_url=data.source_url,
            captured_at=data.captured_at,
            excerpt=data.excerpt,
            content_hash=content_hash,
        )
        .on_conflict_do_nothing()
    )
    return (await session.execute(existing)).scalar_one()
