"""Aplicação das decisões de revisão (spec 08, §5.3; R21 e R22).

Nesta etapa: validação pura (R21, linhas 1 a 6) e montagem de `reasons` (R22). A gravação
(`apply_decisions`) é da T8-25 e continua stub.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DomainLinkStatus
from app.domain.models import ReviewDecisionReport, ReviewDecisionRow, ReviewRowOutcome

REVIEW_INVALID_ID = "REVIEW_INVALID_ID"
REVIEW_INVALID_DECISION = "REVIEW_INVALID_DECISION"
REVIEW_NOTE_TOO_LONG = "REVIEW_NOTE_TOO_LONG"
REVIEW_CONFLICTING_DECISIONS = "REVIEW_CONFLICTING_DECISIONS"

_NOTE_MAX_CHARS = 500  # motivo_decisao cru (R21)
_MANUAL_NOTE_MAX_CHARS = 200  # manual_note gravado em reasons (R22)
_REASONS_MAX_ITEMS = 10  # teto de reasons do vínculo (spec 00 §5.7)
_MANUAL_REVIEW = "manual_review"
_MANUAL_NOTE_PREFIX = "manual_note: "
_WHITESPACE_CONTROLS = frozenset("\t\n\r\v\f")
_CONFIRM_WORDS = frozenset({"CONFIRMAR", "CONFIRMED"})
_REJECT_WORDS = frozenset({"REJEITAR", "REJECTED"})


@dataclass(frozen=True, slots=True)
class PrevalidatedRow:
    """Resultado das checagens sem banco de uma linha. `outcome is None` = segue para a T8-25."""

    line: int
    company_domain_id: UUID | None
    status: DomainLinkStatus | None
    note: str | None
    outcome: ReviewRowOutcome | None


def parse_decision(text: str) -> DomainLinkStatus | None:
    """Vocabulário de `decisao` (R21): vazio → None; desconhecido → ValueError sem o texto."""
    word = text.strip().upper()
    if not word:
        return None
    if word in _CONFIRM_WORDS:
        return DomainLinkStatus.CONFIRMED
    if word in _REJECT_WORDS:
        return DomainLinkStatus.REJECTED
    raise ValueError("invalid decision")


def clean_note(note: str | None) -> str | None:
    """Motivo para `manual_note` (R22): quebra e tab viram espaço, outros controles saem."""
    if note is None:
        return None
    chars: list[str] = []
    for char in note:
        if unicodedata.category(char) != "Cc":
            chars.append(char)
        elif char in _WHITESPACE_CONTROLS:
            chars.append(" ")
    text = "".join(chars).strip()[:_MANUAL_NOTE_MAX_CHARS].rstrip()
    return text or None


def build_reasons(current: Sequence[str], note: str | None) -> tuple[str, ...]:
    """Lista de `reasons` da decisão humana (R22, ADR-0007 P1): sem os itens manuais antigos."""
    kept = [
        item
        for item in current
        if item != _MANUAL_REVIEW and not item.startswith(_MANUAL_NOTE_PREFIX)
    ]
    new = [_MANUAL_REVIEW]
    cleaned = clean_note(note)
    if cleaned is not None:
        new.append(f"{_MANUAL_NOTE_PREFIX}{cleaned}")
    room = _REASONS_MAX_ITEMS - len(new)
    if len(kept) > room:
        kept = kept[len(kept) - room :]  # descarta os mais antigos; os novos nunca saem
    return (*kept, *new)


def _parse_uuid(text: str) -> UUID | None:
    try:
        return UUID(text.strip())
    except ValueError:
        return None


def _rejected(line: int, reason: str) -> ReviewRowOutcome:
    return ReviewRowOutcome(line=line, result="rejected", reason=reason)


def _check_row(row: ReviewDecisionRow) -> PrevalidatedRow:
    """Checagens 1 a 4 de R21, nesta ordem, uma linha por vez."""
    if not row.decision_raw.strip():
        return PrevalidatedRow(
            row.line, None, None, row.note, ReviewRowOutcome(line=row.line, result="skipped")
        )
    company_domain_id = _parse_uuid(row.company_domain_id)
    if company_domain_id is None:
        return PrevalidatedRow(
            row.line, None, None, row.note, _rejected(row.line, REVIEW_INVALID_ID)
        )
    try:
        status = parse_decision(row.decision_raw)
    except ValueError:
        return PrevalidatedRow(
            row.line,
            company_domain_id,
            None,
            row.note,
            _rejected(row.line, REVIEW_INVALID_DECISION),
        )
    if row.note is not None and len(row.note) > _NOTE_MAX_CHARS:
        return PrevalidatedRow(
            row.line, company_domain_id, status, row.note, _rejected(row.line, REVIEW_NOTE_TOO_LONG)
        )
    return PrevalidatedRow(row.line, company_domain_id, status, row.note, None)


def prevalidate(rows: Sequence[ReviewDecisionRow]) -> tuple[PrevalidatedRow, ...]:
    """Validação sem banco (R21): checagens 1 a 4 por linha e, depois, conflito e repetição por id.

    O agrupamento só olha as linhas que passaram nas quatro primeiras checagens. Devolve uma
    entrada por linha, na ordem de entrada; `outcome is None` significa que a linha segue.
    """
    checked = [_check_row(row) for row in rows]
    groups: dict[UUID, list[int]] = {}
    for index, item in enumerate(checked):
        if item.outcome is None and item.company_domain_id is not None:
            groups.setdefault(item.company_domain_id, []).append(index)

    result = list(checked)
    for indexes in groups.values():
        statuses = {checked[i].status for i in indexes}
        if len(statuses) > 1:
            for i in indexes:
                outcome = _rejected(checked[i].line, REVIEW_CONFLICTING_DECISIONS)
                result[i] = replace(checked[i], outcome=outcome)
        else:
            for i in indexes[1:]:
                unchanged = ReviewRowOutcome(line=checked[i].line, result="unchanged")
                result[i] = replace(checked[i], outcome=unchanged)
    return tuple(result)


async def apply_decisions(
    session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime
) -> ReviewDecisionReport:
    raise NotImplementedError("T8: apply_decisions")
