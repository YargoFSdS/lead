"""Repositório de evidências (spec 00 §5.7, `evidence.py`; R16)."""

from __future__ import annotations

import uuid
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.hashing import sha256_hex
from app.domain.constants import EVIDENCE_EXCERPT_MAX_CHARS
from app.repositories.models import EvidenceRow
from app.repositories.types import EvidenceCreate

_FORBIDDEN = ("\x00", "\x1f")
EVIDENCE_URL_MAX_CHARS = 2048  # limita o custo da supressão sobre a URL (revisão final 4, N4)


def evidence_content_hash(kind: str, source_url: str, excerpt: str) -> str:
    """`sha256(kind \\x1f source_url \\x1f excerpt)` (ADR-0007, D8)."""
    return sha256_hex(f"{kind}\x1f{source_url}\x1f{excerpt}")


async def add_evidence(session: AsyncSession, data: EvidenceCreate, *, now: datetime) -> UUID:
    """Grava a evidência; a mesma `(domain_id, company_id, content_hash)` devolve o `id` antigo.

    Recusas (`ValueError` de mensagem fixa, antes de qualquer SQL, sem ecoar o valor): trecho
    longo, `source_url` acima de 2048 caracteres, `\\x00`/`\\x1f` no trecho ou na URL e
    `captured_at` depois de `now` (ADR-0007).
    """
    if len(data.excerpt) > EVIDENCE_EXCERPT_MAX_CHARS:
        raise ValueError(f"excerpt acima de {EVIDENCE_EXCERPT_MAX_CHARS} caracteres")
    if len(data.source_url) > EVIDENCE_URL_MAX_CHARS:
        raise ValueError(f"source_url acima de {EVIDENCE_URL_MAX_CHARS} caracteres")
    if any(c in text for text in (data.excerpt, data.source_url) for c in _FORBIDDEN):
        raise ValueError("invalid evidence text")
    if data.captured_at > now:
        raise ValueError("captured_at in the future")
    content_hash = evidence_content_hash(data.kind.value, data.source_url, data.excerpt)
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
