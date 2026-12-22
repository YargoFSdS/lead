"""Tipos de entrada da montagem das linhas de contato (spec 08, §5.3; R13 a R17).

Nesta etapa só os dataclasses; as funções puras entram nas tarefas seguintes da T8.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    Department,
    DomainLinkKind,
    DomainSource,
    EvidenceKind,
    PhoneLineType,
)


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
