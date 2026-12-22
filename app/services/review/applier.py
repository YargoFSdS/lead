"""Aplicação das decisões de revisão (spec 08, §5.3; R21 e R22).

Nesta etapa: validação pura (R21, linhas 1 a 6) e montagem de `reasons` (R22). A gravação
(`apply_decisions`, T8-25) lê sem trava, grava em ordem crescente e relata na do arquivo.
"""

from __future__ import annotations

import logging
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DecidedBy, DomainLinkStatus
from app.domain.models import ReviewDecisionReport, ReviewDecisionRow, ReviewRowOutcome
from app.repositories import company_domains as links_repo
from app.repositories.models import CompanyDomainRow, DomainRow
from app.repositories.types import LinkDecision

logger = logging.getLogger(__name__)

MANUAL_RULE_VERSION = "manual-v1"
REVIEW_LINK_NOT_FOUND = "REVIEW_LINK_NOT_FOUND"
REVIEW_NOT_IN_REVIEW = "REVIEW_NOT_IN_REVIEW"
REVIEW_SHARED_DOMAIN = "REVIEW_SHARED_DOMAIN"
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


async def _read_is_shared(session: AsyncSession, domain_id: UUID) -> bool:
    """Leitura própria de `domains.is_shared` (sem trava; leitura é permitida)."""
    value = (
        await session.execute(select(DomainRow.is_shared).where(DomainRow.id == domain_id))
    ).scalar_one_or_none()
    return bool(value)


async def _evaluate(
    session: AsyncSession, item: PrevalidatedRow, company_domain_id: UUID, wanted: DomainLinkStatus
) -> tuple[ReviewRowOutcome, CompanyDomainRow | None]:
    """Linhas 7 a 12 de R21, com leituras sem trava (D8-2)."""
    link = await links_repo.get_link_by_id(session, company_domain_id)
    if link is None:
        return _rejected(item.line, REVIEW_LINK_NOT_FOUND), None
    decided = link.status in (DomainLinkStatus.CONFIRMED, DomainLinkStatus.REJECTED)
    if decided and link.decided_by == DecidedBy.HUMAN:
        if link.status == wanted:
            return ReviewRowOutcome(line=item.line, result="unchanged"), None
    elif link.status != DomainLinkStatus.REVIEW_REQUIRED:
        return _rejected(item.line, REVIEW_NOT_IN_REVIEW), None
    if wanted == DomainLinkStatus.CONFIRMED and await _read_is_shared(session, link.domain_id):
        return _rejected(item.line, REVIEW_SHARED_DOMAIN), None
    return ReviewRowOutcome(line=item.line, result="applied"), link


def _sort_key(link: CompanyDomainRow) -> tuple[str, str, str]:
    return (str(link.company_id).lower(), str(link.domain_id).lower(), str(link.id).lower())


async def apply_decisions(
    session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime
) -> ReviewDecisionReport:
    """Aplica as decisões humanas (R21 e R22) na sessão recebida; não confirma nem desfaz."""
    items = prevalidate(rows)
    outcomes: list[ReviewRowOutcome | None] = []
    pending: list[tuple[int, PrevalidatedRow, DomainLinkStatus, CompanyDomainRow]] = []
    for index, item in enumerate(items):  # passo 1: leituras sem trava, ordem do arquivo
        if item.outcome is not None or item.company_domain_id is None or item.status is None:
            outcomes.append(item.outcome)
            continue
        outcome, link = await _evaluate(session, item, item.company_domain_id, item.status)
        outcomes.append(outcome)
        if link is not None:
            pending.append((index, item, item.status, link))

    pending.sort(key=lambda entry: _sort_key(entry[3]))
    for index, item, wanted, link in pending:  # passo 2: gravação em ordem crescente
        decision = LinkDecision(
            company_id=link.company_id,
            domain_id=link.domain_id,
            kind=link.kind,
            source=link.source,
            status=wanted,
            decided_by=DecidedBy.HUMAN,
            inherited=link.inherited,
            rule_version=MANUAL_RULE_VERSION,
            confidence=None if link.confidence is None else float(link.confidence),
            reasons=build_reasons(link.reasons, item.note),
        )
        if await links_repo.decide_link(session, decision, now=now):
            await links_repo.recompute_company_domain_state(
                session, link.company_id, now=now, force=True
            )
        else:
            outcomes[index] = _rejected(item.line, REVIEW_NOT_IN_REVIEW)

    final = tuple(o for o in outcomes if o is not None)  # passo 3: ordem do arquivo
    counts = Counter(o.result for o in final)
    report = ReviewDecisionReport(
        applied=counts["applied"],
        unchanged=counts["unchanged"],
        skipped=counts["skipped"],
        rejected=counts["rejected"],
        outcomes=final,
    )
    logger.info(
        "review.decisions_applied",
        extra={
            "applied": report.applied,
            "unchanged": report.unchanged,
            "skipped": report.skipped,
            "rejected": report.rejected,
        },
    )
    return report
