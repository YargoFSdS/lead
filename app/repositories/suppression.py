"""Repositório da lista de supressão (spec 00 §5.7, `suppression.py`; R17).

Guarda só o `value_hash`; o valor em claro não é gravado, logado nem posto em exceção.
"""

from __future__ import annotations

import html
import re
import unicodedata
import urllib.parse
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, exists, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.hashing import value_hash
from app.domain.constants import EVIDENCE_EXCERPT_MAX_CHARS
from app.domain.enums import ContactType, SuppressionReason
from app.repositories.evidence import evidence_content_hash
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    ContactCheckRow,
    ContactRow,
    EvidenceRow,
    SuppressionRow,
)
from app.repositories.types import SuppressionOutcome

REDACTED = "[suprimido]"
_ZERO_WIDTH = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")
_AT = r"\s*(?:@|\[at\]|\(at\)|\{at\}|\[arroba\]|\(arroba\)|\barroba\b|\bat\b)\s*"
_DOT = r"\s*(?:\.|\[\.\]|\[dot\]|\(dot\)|\[ponto\]|\(ponto\))\s*"
_GAP = r"\D{0,4}"


def _fold(text: str) -> str:
    """Forma comparável: entidades HTML, `%xx`, NFKC e sem caracteres de largura zero."""
    text = urllib.parse.unquote(html.unescape(text))
    return _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", text))


def _email_pattern(normalized_value: str) -> re.Pattern[str]:
    parts = {"@": _AT, ".": _DOT}
    body = "".join(parts.get(c) or re.escape(c) for c in normalized_value)
    return re.compile(body, re.IGNORECASE)


def _phone_patterns(normalized_value: str) -> list[re.Pattern[str]]:
    """Padrões do telefone com e sem prefixo/DDD; o mais longo primeiro."""
    full = re.sub(r"\D", "", normalized_value)
    national = full[2:] if full.startswith("55") and len(full) > 10 else full
    prefix = r"(?<!\d)\+?\(?(?:55" + _GAP + r")?(?:\(?0(?:xx)?\)?" + _GAP + r")?\(?"
    patterns = [re.compile(prefix + _GAP.join(national) + r"(?!\d)")]
    if len(national) > 8:
        local = national[2:]
        patterns.append(re.compile(r"(?<!\d)" + _GAP.join(local) + r"(?!\d)"))
    return patterns


def _patterns(contact_type: ContactType, normalized_value: str) -> list[re.Pattern[str]]:
    if contact_type == ContactType.EMAIL:
        return [_email_pattern(normalized_value)]
    return _phone_patterns(normalized_value)


def _sub_all(patterns: list[re.Pattern[str]], text: str) -> str:
    for pattern in patterns:
        text = pattern.sub(REDACTED, text)
    return text


def _contains(patterns: list[re.Pattern[str]], text: str) -> bool:
    return any(p.search(text) for p in patterns)


def redact_excerpt(contact_type: ContactType, normalized_value: str, excerpt: str) -> str:
    """Troca toda ocorrência do valor por `[suprimido]`, inclusive disfarçada.

    Casa a forma literal; se sobrar o valor depois de decodificar (HTML, `%xx`, NFKC, largura
    zero), refaz a troca no texto decodificado. E-mail aceita `[at]`, `(arroba)`, espaços ao redor
    do `@`; telefone, separadores quaisquer, `0`/`0xx`/`+55` e a forma sem DDD.
    """
    patterns = _patterns(contact_type, normalized_value)
    out = _sub_all(patterns, excerpt)
    folded = _fold(out)
    if _contains(patterns, folded):
        return _sub_all(patterns, folded)
    return out


async def lock_value(session: AsyncSession, contact_type: ContactType, digest: str) -> None:
    """Trava de transação por `(type, value_hash)`: serializa supressão e gravação (R17)."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"{contact_type.value}:{digest}"},
    )


async def _merge_into(session: AsyncSession, redacted_id: UUID, existing_id: UUID) -> None:
    """Passa ligações e contatos da evidência redigida para a existente e apaga a redigida.

    A ligação movida herda o `seq` da apagada (`OVERRIDING SYSTEM VALUE`): a fusão não conta como
    evidência nova para a guarda de `decide_link` (ADR-0007, D9 e P8).
    """
    await session.execute(
        text(
            "INSERT INTO company_domain_evidence (company_domain_id, evidence_id, seq) "
            "OVERRIDING SYSTEM VALUE "
            "SELECT company_domain_id, CAST(:existing AS uuid), seq FROM company_domain_evidence "
            "WHERE evidence_id = :redacted ON CONFLICT DO NOTHING"
        ),
        {"existing": existing_id, "redacted": redacted_id},
    )
    await session.execute(
        update(ContactRow)
        .where(ContactRow.evidence_id == redacted_id)
        .values(evidence_id=existing_id)
    )
    await session.execute(delete(EvidenceRow).where(EvidenceRow.id == redacted_id))


async def _lock_candidates(
    session: AsyncSession,
    evidence_ids: set[UUID],
    company_ids: set[UUID],
    domain_ids: set[UUID],
) -> list[EvidenceRow]:
    """Evidências a examinar (ligadas ao contato e as da mesma empresa/domínio), travadas por `id`.

    A trava em ordem de `id` evita perda de atualização e impasse entre supressões concorrentes.
    """
    scope = [EvidenceRow.id.in_(evidence_ids)] if evidence_ids else []
    if company_ids:
        scope.append(EvidenceRow.company_id.in_(company_ids))
    if domain_ids:
        scope.append(EvidenceRow.domain_id.in_(domain_ids))
    if evidence_ids:
        scope.append(
            EvidenceRow.domain_id.in_(
                select(EvidenceRow.domain_id).where(EvidenceRow.id.in_(evidence_ids))
            )
        )
    if not scope:
        return []
    rows = await session.execute(
        select(EvidenceRow)
        .where(or_(*scope))
        .order_by(EvidenceRow.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars().all())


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
    await lock_value(session, contact_type, digest)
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
        .returning(ContactRow.evidence_id, ContactRow.company_id, ContactRow.domain_id)
    )
    rows = removed.all()
    evidence_ids: set[UUID] = {row[0] for row in rows if row[0] is not None}
    company_ids = {row[1] for row in rows if row[1] is not None}
    domain_ids = {row[2] for row in rows if row[2] is not None}

    checks = await session.execute(
        delete(ContactCheckRow)
        .where(ContactCheckRow.type == contact_type, ContactCheckRow.value_hash == digest)
        .returning(ContactCheckRow.value_hash)
    )
    checks_deleted = len(checks.all())

    patterns = _patterns(contact_type, normalized_value)
    candidates = await _lock_candidates(session, evidence_ids, company_ids, domain_ids)
    evidence_deleted = 0
    evidence_redacted = 0
    for evidence in candidates:
        evidence_id = evidence.id
        linked = evidence_id in evidence_ids
        if linked:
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
        elif not _contains(patterns, evidence.excerpt) and not _contains(
            patterns, _fold(evidence.excerpt)
        ):
            continue
        excerpt = redact_excerpt(contact_type, normalized_value, evidence.excerpt)
        if excerpt == evidence.excerpt:
            if not linked:
                continue
            excerpt = REDACTED  # falha fechada: o trecho ligado ao contato não pode ficar igual
        excerpt = excerpt[:EVIDENCE_EXCERPT_MAX_CHARS]
        new_hash = evidence_content_hash(evidence.kind.value, evidence.source_url, excerpt)
        existing = await session.scalar(
            select(EvidenceRow.id).where(
                EvidenceRow.id != evidence_id,
                EvidenceRow.domain_id == evidence.domain_id,
                EvidenceRow.company_id.is_(None)
                if evidence.company_id is None
                else EvidenceRow.company_id == evidence.company_id,
                EvidenceRow.content_hash == new_hash,
            )
        )
        if existing is not None:
            await _merge_into(session, evidence_id, existing)
            evidence_deleted += 1
            continue
        await session.execute(
            update(EvidenceRow)
            .where(EvidenceRow.id == evidence_id)
            .values(excerpt=excerpt, content_hash=new_hash)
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
