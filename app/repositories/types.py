"""Tipos de entrada e saída compostos dos repositórios (spec 00 §5.7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from app.domain.constants import RULE_VERSION_UNSET
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    Department,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    EmailCheckStatus,
    EmailDomainKind,
    EvidenceKind,
    EvidenceSourceType,
    PhoneCheckStatus,
    PhoneLineType,
    RegistryStatus,
    Step,
)
from app.domain.models import JobOptions


@dataclass(frozen=True, slots=True, kw_only=True)
class CompanyUpsert:
    cnpj: str  # normalizado
    import_id: UUID
    legal_name: str | None = None
    trade_name: str | None = None
    city: str | None = None
    state: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class BulkResult:
    created: int
    updated: int


@dataclass(frozen=True, slots=True, kw_only=True)
class RegistryRecordUpsert:
    cnpj: str
    status: RegistryStatus
    status_date: date | None
    is_head: bool
    legal_nature_code: str | None
    cnae_main: str | None
    email_domain: str | None  # FQDN canônico ou None
    email_domain_kind: EmailDomainKind | None
    snapshot: str  # "YYYY-MM"


@dataclass(frozen=True, slots=True, kw_only=True)
class LinkProposal:
    company_id: UUID
    domain_id: UUID
    kind: DomainLinkKind
    source: DomainSource


@dataclass(frozen=True, slots=True, kw_only=True)
class LinkDecision:
    company_id: UUID
    domain_id: UUID
    kind: DomainLinkKind
    source: DomainSource
    status: DomainLinkStatus  # CONFIRMED, REJECTED ou REVIEW_REQUIRED (nunca CANDIDATE)
    decided_by: DecidedBy
    inherited: bool = False
    rule_version: str = RULE_VERSION_UNSET
    confidence: float | None = None
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceCreate:
    domain_id: UUID
    company_id: UUID | None
    source_type: EvidenceSourceType
    kind: EvidenceKind
    source_url: str
    excerpt: str
    captured_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ContactUpsert:
    type: ContactType
    normalized_value: str
    origin: ContactOrigin
    company_id: UUID | None = None  # obrigatório se origin == IMPORT ou REGISTRY
    domain_id: UUID | None = None  # obrigatório se origin == SITE
    department: Department = Department.UNKNOWN
    department_confidence: float | None = None
    rule_id: str | None = None
    evidence_id: UUID | None = None
    looks_personal: bool = False  # ADR-0005; só a T4 passa True
    deobfuscated: bool = False  # ADR-0005; só a T4 passa True


@dataclass(frozen=True, slots=True, kw_only=True)
class ContactCheckUpsert:
    type: ContactType
    normalized_value: str
    status: EmailCheckStatus | PhoneCheckStatus
    provider: str
    line_type: PhoneLineType | None = None
    expires_at: datetime | None = None
    metadata_minimized: dict[str, str | int | float | bool] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class SuppressionOutcome:
    created: bool  # False se o hash já estava na lista
    contacts_deleted: int
    checks_deleted: int  # 0 ou 1
    evidence_deleted: int
    evidence_redacted: int  # evidências mantidas com o valor trocado por "[suprimido]"


@dataclass(frozen=True, slots=True, kw_only=True)
class JobCreate:
    import_id: UUID
    options: JobOptions
    budget_usd: Decimal
    max_companies: int | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ClaimedItem:
    id: UUID
    job_id: UUID
    company_id: UUID
    step: Step
    attempt: int  # attempt_count depois da reserva (1 na primeira)
    options: JobOptions
    locked_until: datetime  # token de posse: o valor gravado nesta reserva


@dataclass(frozen=True, slots=True, kw_only=True)
class SeedCompany:
    company_id: UUID
    cnpj: str  # vira o próximo cursor


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderUsageCreate:
    job_id: UUID | None
    provider: str
    operation: str
    units: int
    estimated_cost_usd: Decimal
