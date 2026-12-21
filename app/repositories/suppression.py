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
from typing import Literal
from uuid import UUID

from sqlalchemy import delete, exists, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.hashing import value_hash
from app.core.normalize import normalize_email, normalize_phone_br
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
REDACTED_URL = "about:suprimido"  # `source_url` é `Text NOT NULL` sem CHECK: qualquer texto serve
_FOLD_ROUNDS = 16
_INVISIBLE = re.compile(
    "[\u034f\u115f\u1160\u180b-\u180d\u2800\u3164\uffa0\ufe00-\ufe0f\U000e0100-\U000e01ef]"
)
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f]")
_WS = re.compile(r"\s+")
_TAG = re.compile(r"<[^>]{0,200}>")
# `\s{1,3}` e não `\s+`: depois de colapsar os espaços só sobra um, e o limite evita custo
# quadrático em texto de espaços (revisão final 4, N4)
_AT_WORD = re.compile(r"[\[(<{]\s{0,3}(?:at|arroba)\s{0,3}[\])>}]|\s{1,3}(?:at|arroba)(?=\s)", re.I)
_DOT_WORD = re.compile(
    r"[\[(<{]\s{0,3}(?:dot|ponto)\s{0,3}[\])>}]|\s{1,3}(?:dot|ponto)(?=\s)", re.I
)
# entre dois dígitos do telefone, no máximo 3 caracteres: `" - "` (espaço, pontuação, espaço) ou
# até 2 pontuações coladas; `" -- "` (4) continua fora, por causa de datas e pedidos (revisão final
# 4 N5; revisão final 5). Cada alternativa é limitada, então não há custo quadrático.
_PUNCT = r"[().\-/_\u2010-\u2015\u2212·•|*]"
_SEP = r"(?:\s?" + _PUNCT + r"?\s?|" + _PUNCT + r"{2})"
_PHONE_PREFIX = (
    r"(?:0{0,2}\+?" + _SEP + r"55" + _SEP + r")?(?:0" + _SEP + r"(?:xx|\d{2})?" + _SEP + r")?"
)


def _plain_char(c: str) -> str:
    """Sem `Cf` (invisíveis), dígitos de qualquer escrita em ASCII e o ponto ideográfico em `.`."""
    category = unicodedata.category(c)
    if category == "Cf" or (category == "Cc" and not c.isspace()):
        return ""
    if category == "Nd":
        return str(unicodedata.digit(c))
    return "." if c == "\u3002" else c


def _fold(text: str) -> str | None:
    """Forma comparável, ou `None` se não estabiliza em `_FOLD_ROUNDS` rodadas (falha fechada).

    Cada rodada: NFKC, entidades HTML, `%xx`, sem `Cf` nem seletores de variação, `at`/`dot` por
    extenso. Repete até não mudar mais, para pegar camadas aninhadas (`%2540`, `&amp;#64;`).
    """
    for _ in range(_FOLD_ROUNDS):
        new = urllib.parse.unquote(html.unescape(unicodedata.normalize("NFKC", text)))
        new = _CONTROL.sub("", new) if new.isascii() else "".join(map(_plain_char, new))
        new = _WS.sub(" ", _INVISIBLE.sub("", new))
        new = _DOT_WORD.sub(".", _AT_WORD.sub("@", new))
        if new == text:
            return text
        text = new
    return None


def _email_pattern(normalized_value: str) -> re.Pattern[str]:
    """Sem fronteiras de palavra: o valor como substring do texto já normalizado (N3).

    Errar para mais é aceitável, porque o trecho inteiro é trocado; errar para menos deixaria o
    e-mail na base. `\\s?` ao redor de `@` e `.` (os espaços já foram colapsados) e `=40` como `@`.
    """
    local, _, domain = normalized_value.rpartition("@")
    dot = r"\s?\.\s?"

    def labels(part: str) -> str:
        return dot.join(re.escape(label) for label in part.split("."))

    return re.compile(labels(local) + r"\s?(?:@|=40)\s?" + labels(domain), re.IGNORECASE)


def _phone_patterns(normalized_value: str, *, local: bool) -> list[re.Pattern[str]]:
    """Padrões do telefone com DDD (e prefixos opcionais) e, se `local`, só o número local."""
    full = re.sub(r"\D", "", normalized_value)
    national = full[2:] if full.startswith("55") and len(full) > 10 else full
    patterns = [re.compile(r"(?<!\d)" + _PHONE_PREFIX + _SEP.join(national) + r"(?!\d)")]
    if local and len(national) > 8:
        patterns.append(re.compile(r"(?<!\d)" + _SEP.join(national[2:]) + r"(?!\d)"))
    return patterns


def value_patterns(
    contact_type: ContactType, normalized_value: str, *, local: bool = False
) -> list[re.Pattern[str]]:
    """Padrões do valor; valor degenerado (que geraria padrão com backtracking) é recusado.

    `local` acrescenta o telefone sem DDD, só para evidência ligada ao contato apagado: varrer
    evidência não ligada com ele casaria datas, preços e códigos (revisão final 4, N5).
    """
    _validate_value(contact_type, normalized_value)
    if contact_type == ContactType.EMAIL:
        return [_email_pattern(normalized_value)]
    return _phone_patterns(normalized_value, local=local)


def _squash(text: str) -> str:
    """Sem tags HTML e com os espaços colapsados, para o valor partido por marcação (N3)."""
    return _WS.sub(" ", _TAG.sub("", text))


def _hit(patterns: list[re.Pattern[str]], text: str) -> bool:
    """O valor aparece no texto, literal ou disfarçado; fold instável conta como aparece."""
    folded = _fold(text)
    if folded is None:
        return True
    return any(
        p.search(t) for t in (text, _squash(text), folded, _squash(folded)) for p in patterns
    )


def redact_excerpt(
    contact_type: ContactType, normalized_value: str, excerpt: str, *, local: bool = True
) -> str:
    """`[suprimido]` se o trecho contém o valor (literal ou disfarçado), senão o trecho intacto.

    Nunca devolve texto decodificado nem parcial: trecho com o valor é substituído por inteiro.
    `local=False` (evidência não ligada) não usa o telefone sem DDD.
    """
    if _hit(value_patterns(contact_type, normalized_value, local=local), excerpt):
        return REDACTED
    return excerpt


def _validate_value(contact_type: ContactType, normalized_value: str) -> None:
    """Recusa valor que não seja a forma normalizada (mensagem fixa, sem o valor)."""
    if contact_type == ContactType.EMAIL:
        ok = normalize_email(normalized_value) == normalized_value
    else:
        digits = sum(c.isdigit() for c in normalized_value)
        ok = normalize_phone_br(normalized_value) == normalized_value and digits >= 10
    if not ok:
        raise ValueError("valor de supressão inválido")


async def lock_value(
    session: AsyncSession, contact_type: ContactType, digest: str, *, shared: bool = False
) -> None:
    """Trava de transação por `(type, value_hash)` (R17).

    A supressão toma a exclusiva; quem grava contato ou verificação toma a compartilhada: gravações
    não se bloqueiam entre si (sem impasse por ordem de valores) e a supressão espera todas.
    """
    function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    await session.execute(
        text(f"SELECT {function}(hashtextextended(:key, 0))"),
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


async def _in_use(session: AsyncSession, evidence_id: UUID) -> bool:
    return bool(
        await session.scalar(
            select(
                exists().where(ContactRow.evidence_id == evidence_id)
                | exists().where(CompanyDomainEvidenceRow.evidence_id == evidence_id)
            )
        )
    )


async def scrub_evidence(
    session: AsyncSession,
    evidence: EvidenceRow,
    patterns: list[re.Pattern[str]],
    *,
    force: bool,
) -> Literal["none", "redacted", "deleted"]:
    """Troca o trecho inteiro por `[suprimido]` se ele ou a `source_url` tem o valor.

    `force` (evidência ligada ao contato apagado) troca o trecho mesmo sem achar o valor: falha
    fechada. Se o valor está na `source_url`, ela vira `about:suprimido`. O `content_hash` é
    recalculado; se colide com outra evidência do mesmo escopo, funde nela (ADR-0007, D9).
    """
    url_hit = _hit(patterns, evidence.source_url)
    if not (force or url_hit or _hit(patterns, evidence.excerpt)):
        return "none"
    source_url = REDACTED_URL if url_hit else evidence.source_url
    if evidence.excerpt == REDACTED and source_url == evidence.source_url:
        return "none"
    new_hash = evidence_content_hash(evidence.kind.value, source_url, REDACTED)
    existing = await session.scalar(
        select(EvidenceRow.id).where(
            EvidenceRow.id != evidence.id,
            EvidenceRow.domain_id == evidence.domain_id,
            EvidenceRow.company_id.is_(None)
            if evidence.company_id is None
            else EvidenceRow.company_id == evidence.company_id,
            EvidenceRow.content_hash == new_hash,
        )
    )
    if existing is not None:
        await _merge_into(session, evidence.id, existing)
        return "deleted"
    await session.execute(
        update(EvidenceRow)
        .where(EvidenceRow.id == evidence.id)
        .values(excerpt=REDACTED, source_url=source_url, content_hash=new_hash)
    )
    return "redacted"


async def _lock_candidates(
    session: AsyncSession,
    evidence_ids: set[UUID],
    company_ids: set[UUID],
    domain_ids: set[UUID],
) -> list[EvidenceRow]:
    """Evidências a examinar (ligadas ao contato e as da mesma empresa/domínio), travadas por `id`.

    A trava em ordem de `id` evita perda de atualização e impasse entre supressões concorrentes;
    `FOR NO KEY UPDATE` não conflita com o `KEY SHARE` que a FK de um contato novo toma.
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
        .with_for_update(key_share=True)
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
    _validate_value(contact_type, normalized_value)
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

    patterns = value_patterns(contact_type, normalized_value)
    linked_patterns = value_patterns(contact_type, normalized_value, local=True)
    candidates = await _lock_candidates(session, evidence_ids, company_ids, domain_ids)
    evidence_deleted = 0
    evidence_redacted = 0
    for evidence in candidates:
        linked = evidence.id in evidence_ids
        if linked and not await _in_use(session, evidence.id):
            await session.execute(delete(EvidenceRow).where(EvidenceRow.id == evidence.id))
            evidence_deleted += 1
            continue
        outcome = await scrub_evidence(
            session, evidence, linked_patterns if linked else patterns, force=linked
        )
        evidence_deleted += outcome == "deleted"
        evidence_redacted += outcome == "redacted"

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
