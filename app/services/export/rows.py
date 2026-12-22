"""Tipos de entrada e funções de identidade da linha de contato (spec 08, §5.3; R13 a R17).

As funções de exclusão e de deduplicação entram nas tarefas seguintes da T8.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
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
