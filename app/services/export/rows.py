"""Tipos de entrada e funções de identidade da linha de contato (spec 08, §5.3; R13 a R17).

Inclui exclusões (R13 a R15), deduplicação, células sanitizadas (R16, R18) e o fecho da página.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING
from uuid import UUID

from app.core.normalize import email_domain, registrable_domain
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    Department,
    DomainLinkKind,
    DomainSource,
    EmailCheckStatus,
    EvidenceKind,
    IdentityBasis,
    PhoneCheckStatus,
    PhoneLineType,
)
from app.domain.models import ContactScoreInput
from app.repositories.suppression import REDACTED_URL
from app.services.export.csv_safety import sanitize_cell
from app.services.export.formatting import bool_cell, iso_z, ratio_cell

if TYPE_CHECKING:  # evita ciclo: contacts.py importa Candidate daqui
    from app.services.export.contacts import ContactExportFilters, ExportStats


@dataclass(frozen=True, slots=True)
class LinkInfo:
    kind: DomainLinkKind
    source: DomainSource
    inherited: bool
    decided_by: DecidedBy | None
    evidence_kinds: frozenset[EvidenceKind]


@dataclass(frozen=True, slots=True)
class Candidate:
    """Um par (empresa, contato) lido de uma página."""

    cnpj: str
    legal_name: str | None
    trade_name: str | None
    city: str | None
    state: str | None
    contact_type: ContactType
    value: str
    origin: ContactOrigin
    department: Department
    department_confidence: Decimal | None
    looks_personal: bool
    deobfuscated: bool
    first_seen_at: datetime
    last_seen_at: datetime
    evidence_id: UUID | None
    evidence_url: str | None
    evidence_captured_at: datetime | None
    domain_fqdn: str | None
    domain_registrable: str | None
    domain_is_shared: bool
    links: tuple[LinkInfo, ...]
    check_status: str | None
    check_line_type: PhoneLineType | None
    check_checked_at: datetime | None
    check_expires_at: datetime | None


_BASIS_ORDER: tuple[IdentityBasis, ...] = tuple(IdentityBasis)  # primeiro membro = mais forte
_DECIDED_ORDER: tuple[DecidedBy, ...] = tuple(DecidedBy)  # último membro = mais forte
_KIND_ORDER: tuple[DomainLinkKind, ...] = tuple(DomainLinkKind)  # primeiro membro vence empate


def _link_basis(vinculo: LinkInfo) -> IdentityBasis:
    """Linhas 2 a 7 da tabela de R17, aplicadas a um vínculo CONFIRMED."""
    if vinculo.decided_by is DecidedBy.HUMAN:
        return IdentityBasis.HUMAN_REVIEW
    evidencias = vinculo.evidence_kinds
    if vinculo.inherited or (
        EvidenceKind.CNPJ_SAME_ROOT in evidencias and EvidenceKind.CNPJ_EXACT not in evidencias
    ):
        return IdentityBasis.CNPJ_ROOT
    if EvidenceKind.CNPJ_EXACT in evidencias:
        return IdentityBasis.CNPJ_EXACT
    if vinculo.decided_by is DecidedBy.LLM:
        return IdentityBasis.LLM_CORROBORATED
    if vinculo.decided_by is DecidedBy.RULE:
        return IdentityBasis.TWO_SIGNALS
    return IdentityBasis.NONE


def identity_basis(origin: ContactOrigin, links: tuple[LinkInfo, ...]) -> IdentityBasis:
    """Base de identidade de R17. Havendo vários vínculos, vale o de base mais forte."""
    if origin in (ContactOrigin.IMPORT, ContactOrigin.REGISTRY):
        return IdentityBasis.IMPORTED
    if not links:
        return IdentityBasis.NONE
    return min((_link_basis(vinculo) for vinculo in links), key=_BASIS_ORDER.index)


def _link_strength(vinculo: LinkInfo) -> tuple[int, int]:
    decidido = -1 if vinculo.decided_by is None else _DECIDED_ORDER.index(vinculo.decided_by)
    return (decidido, -_KIND_ORDER.index(vinculo.kind))


def strongest_link(links: tuple[LinkInfo, ...]) -> LinkInfo | None:
    """Vínculo de quem decidiu com mais força; empate vai para o tipo que vem antes no enum."""
    return max(links, key=_link_strength, default=None)


def _published_on_company_domain(candidate: Candidate) -> bool:
    if candidate.origin is not ContactOrigin.SITE:
        return False
    if candidate.contact_type is ContactType.PHONE:
        return True
    if candidate.domain_registrable is None:
        return False
    return registrable_domain(email_domain(candidate.value)) == candidate.domain_registrable


def _check_status(candidate: Candidate) -> EmailCheckStatus | PhoneCheckStatus | None:
    if candidate.check_status is None:
        return None
    if candidate.contact_type is ContactType.EMAIL:
        return EmailCheckStatus(candidate.check_status)
    return PhoneCheckStatus(candidate.check_status)


def score_input(candidate: Candidate, now: datetime) -> ContactScoreInput:
    """Monta o `ContactScoreInput` de R17 para uma linha (sem escolher o score)."""
    confianca = candidate.department_confidence
    return ContactScoreInput(
        contact_type=candidate.contact_type,
        origin=candidate.origin,
        has_evidence=candidate.evidence_id is not None,
        suppressed=False,
        identity_basis=identity_basis(candidate.origin, candidate.links),
        published_on_company_domain=_published_on_company_domain(candidate),
        check_status=_check_status(candidate),
        check_expires_at=candidate.check_expires_at,
        now=now,
        department=candidate.department,
        department_confidence=0.0 if confianca is None else float(confianca),
        looks_personal=candidate.looks_personal,
        deobfuscated=candidate.deobfuscated,
    )


def _count(stats: ExportStats, reason: str) -> None:
    stats.excluded[reason] = stats.excluded.get(reason, 0) + 1


def _is_hypothesis(candidate: Candidate) -> bool:
    """R14: contato `SITE` sem evidência, ou com evidência sem `source_url`."""
    if candidate.origin is not ContactOrigin.SITE:
        return False
    return candidate.evidence_id is None or not candidate.evidence_url


def pick_rows(candidates: Sequence[Candidate], stats: ExportStats) -> list[Candidate]:
    """`shared_domain` e `missing_evidence` primeiro; só então `duplicate` (D7)."""
    kept: list[Candidate] = []
    for candidate in candidates:
        if candidate.origin is ContactOrigin.SITE and candidate.domain_is_shared:
            _count(stats, "shared_domain")
        elif _is_hypothesis(candidate):
            _count(stats, "missing_evidence")
        else:
            kept.append(candidate)

    winners: dict[tuple[str, ContactType, str], Candidate] = {}
    order: list[tuple[str, ContactType, str]] = []
    for candidate in kept:
        key = (candidate.cnpj, candidate.contact_type, candidate.value)
        current = winners.get(key)
        if current is None:
            winners[key] = candidate
            order.append(key)
            continue
        _count(stats, "duplicate")
        if _beats(candidate, current):
            winners[key] = candidate
    return [winners[key] for key in order]


def _beats(new: Candidate, current: Candidate) -> bool:
    new_site = new.origin is ContactOrigin.SITE
    current_site = current.origin is ContactOrigin.SITE
    if new_site != current_site:
        return new_site
    if new_site:
        return (new.domain_fqdn or "") < (current.domain_fqdn or "")
    return False


_INVALID_EMAIL = frozenset(
    {
        EmailCheckStatus.SYNTAX_INVALID,
        EmailCheckStatus.DOMAIN_INVALID,
        EmailCheckStatus.UNDELIVERABLE,
    }
)


def is_invalid(candidate: Candidate) -> bool:
    """R15: status que `include_invalid=False` deixa de fora."""
    status = _check_status(candidate)
    if status is None:
        return False
    if candidate.contact_type is ContactType.EMAIL:
        return status in _INVALID_EMAIL
    return status is PhoneCheckStatus.INVALID


def to_cells(candidate: Candidate, score: int) -> tuple[str, ...]:
    """As 23 células de R16, já sanitizadas (R18), na ordem de `CONTACT_EXPORT_COLUMNS`."""
    on_site = candidate.origin is ContactOrigin.SITE
    status = _check_status(candidate)
    if status is None:
        status = (
            EmailCheckStatus.NOT_CHECKED
            if candidate.contact_type is ContactType.EMAIL
            else PhoneCheckStatus.UNKNOWN
        )
    vinculo = strongest_link(candidate.links) if on_site else None
    url = candidate.evidence_url
    if not on_site or url == REDACTED_URL:
        url = None
    is_phone = candidate.contact_type is ContactType.PHONE
    line_type = candidate.check_line_type.value if is_phone and candidate.check_line_type else ""
    confianca = candidate.department_confidence
    cells = (
        candidate.cnpj,
        sanitize_cell(candidate.legal_name),
        sanitize_cell(candidate.trade_name),
        sanitize_cell(candidate.city),
        sanitize_cell(candidate.state),
        candidate.contact_type.value,
        sanitize_cell(candidate.value, e164_phone=is_phone),
        candidate.department.value,
        ratio_cell(confianca),
        candidate.origin.value,
        sanitize_cell(candidate.domain_fqdn) if on_site else "",
        vinculo.source.value if vinculo else "",
        bool_cell(vinculo.inherited) if vinculo else "",
        sanitize_cell(url),
        iso_z(candidate.evidence_captured_at) if on_site else "",
        status.value,
        line_type,
        iso_z(candidate.check_checked_at),
        str(score),
        iso_z(candidate.first_seen_at),
        iso_z(candidate.last_seen_at),
        bool_cell(candidate.looks_personal),
        bool_cell(candidate.deobfuscated),
    )
    return cells


def finish_page(
    candidates: Sequence[Candidate],
    suppressed: AbstractSet[tuple[ContactType, str]],
    scorer: Callable[[ContactScoreInput], int],
    filters: ContactExportFilters,
    now: datetime,
    stats: ExportStats,
) -> list[tuple[str, ...]]:
    """Supressão, validade, score e `min_score`, nesta ordem (R17); devolve linhas ordenadas."""
    rows: list[tuple[str, ContactType, str, tuple[str, ...]]] = []
    for candidate in candidates:
        if (candidate.contact_type, candidate.value) in suppressed:
            _count(stats, "suppressed")
            continue
        if not filters.include_invalid and is_invalid(candidate):
            _count(stats, "invalid")
            continue
        score = scorer(score_input(candidate, now))
        if score < filters.min_score:
            _count(stats, "below_min_score")
            continue
        rows.append(
            (candidate.cnpj, candidate.contact_type, candidate.value, to_cells(candidate, score))
        )
    rows.sort(key=lambda r: (r[0], r[1].value, r[2].encode("utf-8")))
    stats.rows += len(rows)
    return [r[3] for r in rows]
