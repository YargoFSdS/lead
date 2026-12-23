"""Tipos de leitura das consultas da T3 (somente dados)."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    EmailDomainKind,
    EvidenceKind,
    EvidenceSourceType,
)


@dataclass(frozen=True, slots=True)
class LinkView:
    link_id: UUID
    domain_id: UUID
    fqdn: str
    kind: DomainLinkKind
    source: DomainSource
    status: DomainLinkStatus
    decided_by: DecidedBy | None
    rule_version: str | None
    checked_at: datetime | None
    created_at: datetime
    reasons: tuple[str, ...]
    domain_is_shared: bool


@dataclass(frozen=True, slots=True)
class RegistryView:
    email_domain: str | None
    email_domain_kind: EmailDomainKind | None
    email_domain_root_count: int | None


@dataclass(frozen=True, slots=True)
class EvidenceView:
    evidence_id: UUID
    kind: EvidenceKind
    source_type: EvidenceSourceType
    source_url: str
    excerpt: str
    captured_at: datetime
