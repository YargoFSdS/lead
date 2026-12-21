"""Modelos ORM do esquema (spec 00 §5.6). Sem relationship(); sem default de data."""

from __future__ import annotations

import datetime as dt
import enum
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.enums import (
    CompanyDomainState,
    ContactOrigin,
    ContactType,
    DecidedBy,
    Department,
    DnsStatus,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    EmailDomainKind,
    EvidenceKind,
    EvidenceSourceType,
    ImportKind,
    ImportStatus,
    JobItemStatus,
    JobStatus,
    MxStatus,
    PhoneLineType,
    RegistryStatus,
    SharedReason,
    Step,
    SuppressionReason,
)

NAMING = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _enum(cls: type[enum.StrEnum], name: str) -> SAEnum:
    return SAEnum(cls, name=name, native_enum=True)


_TS = DateTime(timezone=True)
_CNPJ_RE = "cnpj ~ '^[0-9A-Z]{12}[0-9]{2}$'"
_HASH64 = "{c} ~ '^[0-9a-f]{{64}}$'"


class ImportRow(Base):
    __tablename__ = "imports"
    __table_args__ = (
        CheckConstraint(
            "row_count >= 0 AND accepted_count >= 0 AND rejected_count >= 0",
            name="counts",
        ),
        CheckConstraint(_HASH64.format(c="sha256"), name="sha256"),
        UniqueConstraint("kind", "sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    kind: Mapped[ImportKind] = mapped_column(_enum(ImportKind, "import_kind"))
    filename: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(CHAR(64))
    status: Mapped[ImportStatus] = mapped_column(_enum(ImportStatus, "import_status"))
    row_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    accepted_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    rejected_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    rejected_report: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'")
    )
    created_at: Mapped[dt.datetime] = mapped_column(_TS)


class CompanyRow(Base):
    __tablename__ = "companies"
    __table_args__ = (
        UniqueConstraint("cnpj"),
        CheckConstraint(_CNPJ_RE, name="cnpj_format"),
        CheckConstraint("cnpj_root = left(cnpj, 8)", name="cnpj_root"),
        CheckConstraint("is_head = (substr(cnpj, 9, 4) = '0001')", name="is_head"),
        CheckConstraint("state IS NULL OR state ~ '^[A-Z]{2}$'", name="state"),
        Index(None, "cnpj_root"),
        Index(None, "domain_state", "eligibility"),
        Index(None, "import_id", "cnpj"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    cnpj: Mapped[str] = mapped_column(String(14))
    cnpj_root: Mapped[str] = mapped_column(String(8))
    is_head: Mapped[bool] = mapped_column(Boolean)
    legal_name: Mapped[str | None] = mapped_column(Text)
    trade_name: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    state: Mapped[str | None] = mapped_column(CHAR(2))
    eligibility: Mapped[Eligibility] = mapped_column(
        _enum(Eligibility, "eligibility"), server_default="PENDING"
    )
    domain_state: Mapped[CompanyDomainState] = mapped_column(
        _enum(CompanyDomainState, "company_domain_state"), server_default="PENDING"
    )
    domain_state_at: Mapped[dt.datetime | None] = mapped_column(_TS)
    last_search_at: Mapped[dt.datetime | None] = mapped_column(_TS)
    import_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("imports.id", ondelete="RESTRICT")
    )
    created_at: Mapped[dt.datetime] = mapped_column(_TS)
    updated_at: Mapped[dt.datetime] = mapped_column(_TS)


class RegistryRecordRow(Base):
    __tablename__ = "registry_records"
    __table_args__ = (
        CheckConstraint(_CNPJ_RE, name="cnpj_format"),
        CheckConstraint("snapshot ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name="snapshot"),
        CheckConstraint(
            "email_domain IS NULL OR email_domain = lower(email_domain)",
            name="email_domain",
        ),
        CheckConstraint("(email_domain IS NULL) = (email_domain_kind IS NULL)", name="email_kind"),
        CheckConstraint(
            "email_domain_root_count IS NULL OR email_domain_root_count >= 0",
            name="root_count",
        ),
        Index(None, "email_domain"),
    )

    cnpj: Mapped[str] = mapped_column(String(14), primary_key=True)
    status: Mapped[RegistryStatus] = mapped_column(_enum(RegistryStatus, "registry_status"))
    status_date: Mapped[dt.date | None] = mapped_column(Date)
    is_head: Mapped[bool] = mapped_column(Boolean)
    legal_nature_code: Mapped[str | None] = mapped_column(String(4))
    cnae_main: Mapped[str | None] = mapped_column(String(7))
    email_domain: Mapped[str | None] = mapped_column(Text)
    email_domain_kind: Mapped[EmailDomainKind | None] = mapped_column(
        _enum(EmailDomainKind, "email_domain_kind")
    )
    email_domain_root_count: Mapped[int | None] = mapped_column(Integer)
    snapshot: Mapped[str] = mapped_column(String(7))
    loaded_at: Mapped[dt.datetime] = mapped_column(_TS)


class DomainRow(Base):
    __tablename__ = "domains"
    __table_args__ = (
        UniqueConstraint("fqdn"),
        CheckConstraint("fqdn = lower(fqdn)", name="fqdn_lower"),
        CheckConstraint("registrable_domain = lower(registrable_domain)", name="registrable_lower"),
        CheckConstraint("is_shared = (shared_reason IS NOT NULL)", name="shared"),
        Index(None, "registrable_domain"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    fqdn: Mapped[str] = mapped_column(Text)
    registrable_domain: Mapped[str] = mapped_column(Text)
    dns_status: Mapped[DnsStatus] = mapped_column(
        _enum(DnsStatus, "dns_status"), server_default="NOT_CHECKED"
    )
    mx_status: Mapped[MxStatus] = mapped_column(
        _enum(MxStatus, "mx_status"), server_default="NOT_CHECKED"
    )
    catch_all: Mapped[bool | None] = mapped_column(Boolean)
    needs_js: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    is_shared: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    shared_reason: Mapped[SharedReason | None] = mapped_column(_enum(SharedReason, "shared_reason"))
    checked_at: Mapped[dt.datetime | None] = mapped_column(_TS)
    crawled_at: Mapped[dt.datetime | None] = mapped_column(_TS)


class CompanyDomainRow(Base):
    __tablename__ = "company_domains"
    __table_args__ = (
        UniqueConstraint("company_id", "domain_id", "kind"),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence",
        ),
        CheckConstraint("(status = 'CANDIDATE') = (decided_by IS NULL)", name="decided"),
        Index(None, "domain_id"),
        Index(
            "ix_company_domains_review",
            "company_id",
            postgresql_where=text("status = 'REVIEW_REQUIRED'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("companies.id", ondelete="CASCADE")
    )
    domain_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("domains.id", ondelete="CASCADE"))
    kind: Mapped[DomainLinkKind] = mapped_column(_enum(DomainLinkKind, "domain_link_kind"))
    status: Mapped[DomainLinkStatus] = mapped_column(
        _enum(DomainLinkStatus, "domain_link_status"), server_default="CANDIDATE"
    )
    source: Mapped[DomainSource] = mapped_column(_enum(DomainSource, "domain_source"))
    decided_by: Mapped[DecidedBy | None] = mapped_column(_enum(DecidedBy, "decided_by"))
    inherited: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    rule_version: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    reasons: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'"))
    checked_at: Mapped[dt.datetime | None] = mapped_column(_TS)
    evidence_seq_at_decision: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[dt.datetime] = mapped_column(_TS)
    updated_at: Mapped[dt.datetime] = mapped_column(_TS)


class EvidenceRow(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        CheckConstraint("char_length(excerpt) <= 300", name="excerpt_len"),
        CheckConstraint(_HASH64.format(c="content_hash"), name="content_hash"),
        Index(None, "domain_id"),
        Index(None, "company_id"),
        Index(
            "uq_evidence_domain_hash",
            "domain_id",
            "content_hash",
            unique=True,
            postgresql_where=text("company_id IS NULL"),
        ),
        Index(
            "uq_evidence_company_hash",
            "domain_id",
            "company_id",
            "content_hash",
            unique=True,
            postgresql_where=text("company_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    domain_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("domains.id", ondelete="CASCADE"))
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("companies.id", ondelete="CASCADE")
    )
    source_type: Mapped[EvidenceSourceType] = mapped_column(
        _enum(EvidenceSourceType, "evidence_source_type")
    )
    kind: Mapped[EvidenceKind] = mapped_column(_enum(EvidenceKind, "evidence_kind"))
    source_url: Mapped[str] = mapped_column(Text)
    captured_at: Mapped[dt.datetime] = mapped_column(_TS)
    excerpt: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(CHAR(64))


class CompanyDomainEvidenceRow(Base):
    __tablename__ = "company_domain_evidence"
    __table_args__ = (
        PrimaryKeyConstraint("company_domain_id", "evidence_id"),
        Index(None, "evidence_id"),
    )

    company_domain_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("company_domains.id", ondelete="CASCADE")
    )
    evidence_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("evidence.id", ondelete="CASCADE")
    )
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)


class ContactRow(Base):
    __tablename__ = "contacts"
    __table_args__ = (
        CheckConstraint("num_nonnulls(company_id, domain_id) = 1", name="one_owner"),
        CheckConstraint(
            "(origin IN ('IMPORT', 'REGISTRY')) = (company_id IS NOT NULL)",
            name="origin_owner",
        ),
        CheckConstraint(_HASH64.format(c="value_hash"), name="value_hash"),
        CheckConstraint(
            "department_confidence IS NULL OR "
            "(department_confidence >= 0 AND department_confidence <= 1)",
            name="dept_confidence",
        ),
        Index(
            "uq_contacts_company_value",
            "company_id",
            "type",
            "normalized_value",
            unique=True,
            postgresql_where=text("company_id IS NOT NULL"),
        ),
        Index(
            "uq_contacts_domain_value",
            "domain_id",
            "type",
            "normalized_value",
            unique=True,
            postgresql_where=text("domain_id IS NOT NULL"),
        ),
        Index(None, "type", "value_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    company_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("companies.id", ondelete="CASCADE")
    )
    domain_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("domains.id", ondelete="CASCADE")
    )
    type: Mapped[ContactType] = mapped_column(_enum(ContactType, "contact_type"))
    normalized_value: Mapped[str] = mapped_column(Text)
    value_hash: Mapped[str] = mapped_column(CHAR(64))
    department: Mapped[Department] = mapped_column(
        _enum(Department, "department"), server_default="UNKNOWN"
    )
    department_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    rule_id: Mapped[str | None] = mapped_column(Text)
    origin: Mapped[ContactOrigin] = mapped_column(_enum(ContactOrigin, "contact_origin"))
    looks_personal: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    deobfuscated: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("evidence.id", ondelete="SET NULL")
    )
    first_seen_at: Mapped[dt.datetime] = mapped_column(_TS)
    last_seen_at: Mapped[dt.datetime] = mapped_column(_TS)


class ContactCheckRow(Base):
    __tablename__ = "contact_checks"
    __table_args__ = (
        PrimaryKeyConstraint("type", "value_hash"),
        CheckConstraint(
            "(type = 'EMAIL' AND status IN ('NOT_CHECKED','SYNTAX_INVALID','DOMAIN_INVALID',"
            "'DELIVERABLE','UNDELIVERABLE','CATCH_ALL','UNKNOWN','TEMPORARY_ERROR')) "
            "OR (type = 'PHONE' AND status IN ('INVALID','FORMAT_VALID','UNKNOWN'))",
            name="status_by_type",
        ),
        CheckConstraint("type = 'PHONE' OR line_type IS NULL", name="line_type"),
        CheckConstraint(_HASH64.format(c="value_hash"), name="value_hash"),
    )

    type: Mapped[ContactType] = mapped_column(_enum(ContactType, "contact_type"))
    value_hash: Mapped[str] = mapped_column(CHAR(64))
    status: Mapped[str] = mapped_column(String(20))
    line_type: Mapped[PhoneLineType | None] = mapped_column(_enum(PhoneLineType, "phone_line_type"))
    provider: Mapped[str] = mapped_column(Text)
    checked_at: Mapped[dt.datetime] = mapped_column(_TS)
    expires_at: Mapped[dt.datetime | None] = mapped_column(_TS)
    metadata_minimized: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))


class JobRow(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("idempotency_key"),
        CheckConstraint("budget_usd >= 0 AND reserved_usd >= 0 AND spent_usd >= 0", name="money"),
        CheckConstraint("max_companies IS NULL OR max_companies > 0", name="max_companies"),
        Index(None, "status"),
        Index(None, "import_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    import_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("imports.id", ondelete="RESTRICT")
    )
    status: Mapped[JobStatus] = mapped_column(
        _enum(JobStatus, "job_status"), server_default="QUEUED"
    )
    options: Mapped[dict[str, Any]] = mapped_column(JSONB)
    max_companies: Mapped[int | None] = mapped_column(Integer)
    budget_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default=text("0"))
    spent_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default=text("0"))
    counters: Mapped[dict[str, int]] = mapped_column(JSONB, server_default=text("'{}'"))
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    seed_cursor: Mapped[str | None] = mapped_column(String(14))
    seeded_at: Mapped[dt.datetime | None] = mapped_column(_TS)
    created_at: Mapped[dt.datetime] = mapped_column(_TS)
    started_at: Mapped[dt.datetime | None] = mapped_column(_TS)
    finished_at: Mapped[dt.datetime | None] = mapped_column(_TS)


class JobItemRow(Base):
    __tablename__ = "job_items"
    __table_args__ = (
        UniqueConstraint("job_id", "company_id", "step"),
        CheckConstraint("attempt_count >= 0", name="attempt"),
        CheckConstraint("priority BETWEEN 0 AND 5", name="priority"),
        Index(None, "status", "next_retry_at"),
        Index("ix_job_items_claim", "job_id", "status", text("priority DESC"), "seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    job_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("jobs.id", ondelete="CASCADE"))
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("companies.id", ondelete="CASCADE")
    )
    step: Mapped[Step] = mapped_column(_enum(Step, "step"))
    status: Mapped[JobItemStatus] = mapped_column(
        _enum(JobItemStatus, "job_item_status"), server_default="PENDING"
    )
    priority: Mapped[int] = mapped_column(SmallInteger)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    next_retry_at: Mapped[dt.datetime | None] = mapped_column(_TS)
    locked_until: Mapped[dt.datetime | None] = mapped_column(_TS)
    error_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(_TS)
    updated_at: Mapped[dt.datetime] = mapped_column(_TS)


class ProviderUsageRow(Base):
    __tablename__ = "provider_usage"
    __table_args__ = (
        CheckConstraint("units >= 0", name="units"),
        CheckConstraint(
            "estimated_cost_usd >= 0 AND (actual_cost_usd IS NULL OR actual_cost_usd >= 0)",
            name="costs",
        ),
        Index(None, "job_id", "provider", "operation"),
        Index(None, "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("jobs.id", ondelete="SET NULL")
    )
    provider: Mapped[str] = mapped_column(Text)
    operation: Mapped[str] = mapped_column(Text)
    units: Mapped[int] = mapped_column(Integer)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    actual_cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    metadata_minimized: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'"))
    created_at: Mapped[dt.datetime] = mapped_column(_TS)


class SuppressionRow(Base):
    __tablename__ = "suppression_list"
    __table_args__ = (
        PrimaryKeyConstraint("type", "value_hash"),
        CheckConstraint(_HASH64.format(c="value_hash"), name="value_hash"),
    )

    type: Mapped[ContactType] = mapped_column(_enum(ContactType, "contact_type"))
    value_hash: Mapped[str] = mapped_column(CHAR(64))
    reason: Mapped[SuppressionReason] = mapped_column(
        _enum(SuppressionReason, "suppression_reason")
    )
    created_at: Mapped[dt.datetime] = mapped_column(_TS)
