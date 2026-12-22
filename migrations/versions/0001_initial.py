"""Esquema inicial: tipos enum e tabelas (13 tabelas).

Escrita à mão (spec 00 §5.6). Os valores dos enums são literais de propósito: a
migração não pode mudar quando o código muda.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ENUMS: dict[str, tuple[str, ...]] = {
    "import_kind": ("COMPANIES", "REVIEW_DECISIONS"),
    "import_status": ("PROCESSING", "COMPLETED", "FAILED"),
    "eligibility": ("PENDING", "ELIGIBLE", "INELIGIBLE", "NOT_IN_REGISTRY"),
    "company_domain_state": (
        "PENDING",
        "FREE_EXHAUSTED",
        "CONFIRMED",
        "REVIEW_REQUIRED",
        "NOT_FOUND",
    ),
    "registry_status": ("ACTIVE", "SUSPENDED", "UNFIT", "CLOSED", "VOID"),
    "email_domain_kind": ("CORPORATE", "FREE_PROVIDER", "SHARED"),
    "dns_status": ("NOT_CHECKED", "RESOLVES", "NXDOMAIN", "NO_ADDRESS", "TEMPORARY_ERROR"),
    "mx_status": (
        "NOT_CHECKED",
        "HAS_MX",
        "IMPLICIT_MX",
        "NULL_MX",
        "NO_MX",
        "TEMPORARY_ERROR",
    ),
    "shared_reason": ("REGISTRY_ROOT_COUNT", "LINK_ROOT_COUNT", "MANUAL"),
    "domain_link_kind": ("WEBSITE", "EMAIL"),
    "domain_link_status": ("CANDIDATE", "CONFIRMED", "REJECTED", "REVIEW_REQUIRED"),
    "domain_source": (
        "INFORMED",
        "IMPORT_EMAIL",
        "REGISTRY_EMAIL",
        "GROUP",
        "HEURISTIC",
        "SEARCH",
    ),
    "decided_by": ("LLM", "RULE", "HUMAN"),
    "evidence_source_type": ("PAGE_TEXT", "MAILTO", "TEL", "STRUCTURED_DATA"),
    "evidence_kind": (
        "CNPJ_EXACT",
        "CNPJ_SAME_ROOT",
        "CNPJ_OTHER_ROOT",
        "NAME_MATCH",
        "CITY_STATE",
        "ADDRESS",
        "AREA_CODE",
        "CONTACT_PUBLISHED",
    ),
    "contact_type": ("EMAIL", "PHONE"),
    "department": (
        "HUMAN_RESOURCES",
        "TECHNOLOGY",
        "FINANCE",
        "TAX",
        "ACCOUNTING",
        "SALES",
        "PROCUREMENT",
        "LEGAL",
        "ADMIN",
        "CUSTOMER_SERVICE",
        "GENERAL",
        "UNKNOWN",
    ),
    "contact_origin": ("IMPORT", "SITE", "REGISTRY"),
    "phone_line_type": ("FIXED", "MOBILE", "TOLL_FREE", "UNKNOWN"),
    "job_status": (
        "QUEUED",
        "RUNNING",
        "PAUSED_BUDGET",
        "COMPLETED",
        "COMPLETED_WITH_ERRORS",
        "FAILED",
        "CANCELLED",
    ),
    "step": (
        "REGISTRY",
        "DOMAIN_FREE",
        "DOMAIN_PAID",
        "CONTACTS",
        "VALIDATE_FREE",
        "VALIDATE_PAID",
    ),
    "job_item_status": (
        "PENDING",
        "RUNNING",
        "DONE",
        "SKIPPED",
        "FAILED",
        "WAITING_BUDGET",
        "CANCELLED",
    ),
    "suppression_reason": ("OPPOSITION", "BLOCK"),
}

TS = sa.DateTime(timezone=True)
HASH_RE = "{c} ~ '^[0-9a-f]{{64}}$'"
CNPJ_RE = "cnpj ~ '^[0-9A-Z]{12}[0-9]{2}$'"


def enum(name: str) -> pg.ENUM:
    """Referência a um tipo já criado (não emite CREATE TYPE)."""
    return pg.ENUM(*ENUMS[name], name=name, create_type=False)


def upgrade() -> None:
    for name, values in ENUMS.items():
        pg.ENUM(*values, name=name).create(op.get_bind(), checkfirst=False)

    op.create_table(
        "imports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("kind", enum("import_kind"), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        sa.Column("status", enum("import_status"), nullable=False),
        sa.Column("row_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("accepted_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("rejected_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("rejected_report", pg.JSONB(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_imports")),
        sa.UniqueConstraint("kind", "sha256", name=op.f("uq_imports_kind_sha256")),
        sa.CheckConstraint(
            "row_count >= 0 AND accepted_count >= 0 AND rejected_count >= 0",
            name=op.f("ck_imports_counts"),
        ),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_imports_sha256")),
    )

    op.create_table(
        "companies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cnpj", sa.String(14), nullable=False),
        sa.Column("cnpj_root", sa.String(8), nullable=False),
        sa.Column("is_head", sa.Boolean(), nullable=False),
        sa.Column("legal_name", sa.Text(), nullable=True),
        sa.Column("trade_name", sa.Text(), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column("state", sa.CHAR(2), nullable=True),
        sa.Column("eligibility", enum("eligibility"), server_default="PENDING", nullable=False),
        sa.Column(
            "domain_state",
            enum("company_domain_state"),
            server_default="PENDING",
            nullable=False,
        ),
        sa.Column("domain_state_at", TS, nullable=True),
        sa.Column("last_search_at", TS, nullable=True),
        sa.Column("import_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_companies")),
        sa.UniqueConstraint("cnpj", name=op.f("uq_companies_cnpj")),
        sa.ForeignKeyConstraint(
            ["import_id"],
            ["imports.id"],
            name=op.f("fk_companies_import_id_imports"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(CNPJ_RE, name=op.f("ck_companies_cnpj_format")),
        sa.CheckConstraint("cnpj_root = left(cnpj, 8)", name=op.f("ck_companies_cnpj_root")),
        sa.CheckConstraint(
            "is_head = (substr(cnpj, 9, 4) = '0001')", name=op.f("ck_companies_is_head")
        ),
        sa.CheckConstraint(
            "state IS NULL OR state ~ '^[A-Z]{2}$'", name=op.f("ck_companies_state")
        ),
    )
    op.create_index(op.f("ix_companies_cnpj_root"), "companies", ["cnpj_root"])
    op.create_index(
        op.f("ix_companies_domain_state_eligibility"),
        "companies",
        ["domain_state", "eligibility"],
    )
    op.create_index(op.f("ix_companies_import_id_cnpj"), "companies", ["import_id", "cnpj"])

    op.create_table(
        "registry_records",
        sa.Column("cnpj", sa.String(14), nullable=False),
        sa.Column("status", enum("registry_status"), nullable=False),
        sa.Column("status_date", sa.Date(), nullable=True),
        sa.Column("is_head", sa.Boolean(), nullable=False),
        sa.Column("legal_nature_code", sa.String(4), nullable=True),
        sa.Column("cnae_main", sa.String(7), nullable=True),
        sa.Column("email_domain", sa.Text(), nullable=True),
        sa.Column("email_domain_kind", enum("email_domain_kind"), nullable=True),
        sa.Column("email_domain_root_count", sa.Integer(), nullable=True),
        sa.Column("snapshot", sa.String(7), nullable=False),
        sa.Column("loaded_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("cnpj", name=op.f("pk_registry_records")),
        sa.CheckConstraint(CNPJ_RE, name=op.f("ck_registry_records_cnpj_format")),
        sa.CheckConstraint(
            "snapshot ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name=op.f("ck_registry_records_snapshot")
        ),
        sa.CheckConstraint(
            "email_domain IS NULL OR email_domain = lower(email_domain)",
            name=op.f("ck_registry_records_email_domain"),
        ),
        sa.CheckConstraint(
            "(email_domain IS NULL) = (email_domain_kind IS NULL)",
            name=op.f("ck_registry_records_email_kind"),
        ),
        sa.CheckConstraint(
            "email_domain_root_count IS NULL OR email_domain_root_count >= 0",
            name=op.f("ck_registry_records_root_count"),
        ),
    )
    op.create_index(op.f("ix_registry_records_email_domain"), "registry_records", ["email_domain"])

    op.create_table(
        "domains",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fqdn", sa.Text(), nullable=False),
        sa.Column("registrable_domain", sa.Text(), nullable=False),
        sa.Column("dns_status", enum("dns_status"), server_default="NOT_CHECKED", nullable=False),
        sa.Column("mx_status", enum("mx_status"), server_default="NOT_CHECKED", nullable=False),
        sa.Column("catch_all", sa.Boolean(), nullable=True),
        sa.Column("needs_js", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_shared", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("shared_reason", enum("shared_reason"), nullable=True),
        sa.Column("checked_at", TS, nullable=True),
        sa.Column("crawled_at", TS, nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_domains")),
        sa.UniqueConstraint("fqdn", name=op.f("uq_domains_fqdn")),
        sa.CheckConstraint("fqdn = lower(fqdn)", name=op.f("ck_domains_fqdn_lower")),
        sa.CheckConstraint(
            "registrable_domain = lower(registrable_domain)",
            name=op.f("ck_domains_registrable_lower"),
        ),
        sa.CheckConstraint(
            "is_shared = (shared_reason IS NOT NULL)", name=op.f("ck_domains_shared")
        ),
    )
    op.create_index(op.f("ix_domains_registrable_domain"), "domains", ["registrable_domain"])

    op.create_table(
        "company_domains",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("domain_id", sa.Uuid(), nullable=False),
        sa.Column("kind", enum("domain_link_kind"), nullable=False),
        sa.Column("status", enum("domain_link_status"), server_default="CANDIDATE", nullable=False),
        sa.Column("source", enum("domain_source"), nullable=False),
        sa.Column("decided_by", enum("decided_by"), nullable=True),
        sa.Column("inherited", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("rule_version", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("reasons", pg.JSONB(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("checked_at", TS, nullable=True),
        sa.Column("evidence_seq_at_decision", sa.BigInteger(), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_domains")),
        sa.UniqueConstraint(
            "company_id",
            "domain_id",
            "kind",
            name=op.f("uq_company_domains_company_id_domain_id_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_company_domains_company_id_companies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["domain_id"],
            ["domains.id"],
            name=op.f("fk_company_domains_domain_id_domains"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name=op.f("ck_company_domains_confidence"),
        ),
        sa.CheckConstraint(
            "(status = 'CANDIDATE') = (decided_by IS NULL)", name=op.f("ck_company_domains_decided")
        ),
    )
    op.create_index(op.f("ix_company_domains_domain_id"), "company_domains", ["domain_id"])
    op.create_index(
        "ix_company_domains_review",
        "company_domains",
        ["company_id"],
        postgresql_where=sa.text("status = 'REVIEW_REQUIRED'"),
    )

    op.create_table(
        "evidence",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("domain_id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Uuid(), nullable=True),
        sa.Column("source_type", enum("evidence_source_type"), nullable=False),
        sa.Column("kind", enum("evidence_kind"), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("captured_at", TS, nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.CHAR(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence")),
        sa.ForeignKeyConstraint(
            ["domain_id"],
            ["domains.id"],
            name=op.f("fk_evidence_domain_id_domains"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_evidence_company_id_companies"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("char_length(excerpt) <= 300", name=op.f("ck_evidence_excerpt_len")),
        sa.CheckConstraint(
            "content_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_evidence_content_hash")
        ),
    )
    op.create_index(op.f("ix_evidence_domain_id"), "evidence", ["domain_id"])
    op.create_index(op.f("ix_evidence_company_id"), "evidence", ["company_id"])
    op.create_index(
        "uq_evidence_domain_hash",
        "evidence",
        ["domain_id", "content_hash"],
        unique=True,
        postgresql_where=sa.text("company_id IS NULL"),
    )
    op.create_index(
        "uq_evidence_company_hash",
        "evidence",
        ["domain_id", "company_id", "content_hash"],
        unique=True,
        postgresql_where=sa.text("company_id IS NOT NULL"),
    )

    op.create_table(
        "company_domain_evidence",
        sa.Column("company_domain_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.PrimaryKeyConstraint(
            "company_domain_id", "evidence_id", name=op.f("pk_company_domain_evidence")
        ),
        sa.ForeignKeyConstraint(
            ["company_domain_id"],
            ["company_domains.id"],
            name=op.f("fk_company_domain_evidence_company_domain_id_company_domains"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence.id"],
            name=op.f("fk_company_domain_evidence_evidence_id_evidence"),
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        op.f("ix_company_domain_evidence_evidence_id"), "company_domain_evidence", ["evidence_id"]
    )

    op.create_table(
        "contacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Uuid(), nullable=True),
        sa.Column("domain_id", sa.Uuid(), nullable=True),
        sa.Column("type", enum("contact_type"), nullable=False),
        sa.Column("normalized_value", sa.Text(), nullable=False),
        sa.Column("value_hash", sa.CHAR(64), nullable=False),
        sa.Column("department", enum("department"), server_default="UNKNOWN", nullable=False),
        sa.Column("department_confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("rule_id", sa.Text(), nullable=True),
        sa.Column("origin", enum("contact_origin"), nullable=False),
        sa.Column("looks_personal", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("deobfuscated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=True),
        sa.Column("first_seen_at", TS, nullable=False),
        sa.Column("last_seen_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contacts")),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_contacts_company_id_companies"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["domain_id"],
            ["domains.id"],
            name=op.f("fk_contacts_domain_id_domains"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence.id"],
            name=op.f("fk_contacts_evidence_id_evidence"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint("num_nonnulls(company_id, domain_id) = 1", name=op.f("ck_contacts_one_owner")),
        sa.CheckConstraint(
            "(origin IN ('IMPORT', 'REGISTRY')) = (company_id IS NOT NULL)",
            name=op.f("ck_contacts_origin_owner"),
        ),
        sa.CheckConstraint(HASH_RE.format(c="value_hash"), name=op.f("ck_contacts_value_hash")),
        sa.CheckConstraint(
            "department_confidence IS NULL OR "
            "(department_confidence >= 0 AND department_confidence <= 1)",
            name=op.f("ck_contacts_dept_confidence"),
        ),
    )
    op.create_index(
        "uq_contacts_company_value",
        "contacts",
        ["company_id", "type", "normalized_value"],
        unique=True,
        postgresql_where=sa.text("company_id IS NOT NULL"),
    )
    op.create_index(
        "uq_contacts_domain_value",
        "contacts",
        ["domain_id", "type", "normalized_value"],
        unique=True,
        postgresql_where=sa.text("domain_id IS NOT NULL"),
    )
    op.create_index(op.f("ix_contacts_type_value_hash"), "contacts", ["type", "value_hash"])

    op.create_table(
        "contact_checks",
        sa.Column("type", enum("contact_type"), nullable=False),
        sa.Column("value_hash", sa.CHAR(64), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("line_type", enum("phone_line_type"), nullable=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("checked_at", TS, nullable=False),
        sa.Column("expires_at", TS, nullable=True),
        sa.Column(
            "metadata_minimized", pg.JSONB(), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.PrimaryKeyConstraint("type", "value_hash", name=op.f("pk_contact_checks")),
        sa.CheckConstraint(
            "(type = 'EMAIL' AND status IN ('NOT_CHECKED','SYNTAX_INVALID','DOMAIN_INVALID',"
            "'DELIVERABLE','UNDELIVERABLE','CATCH_ALL','UNKNOWN','TEMPORARY_ERROR')) "
            "OR (type = 'PHONE' AND status IN ('INVALID','FORMAT_VALID','UNKNOWN'))",
            name=op.f("ck_contact_checks_status_by_type"),
        ),
        sa.CheckConstraint(
            "type = 'PHONE' OR line_type IS NULL", name=op.f("ck_contact_checks_line_type")
        ),
        sa.CheckConstraint(
            HASH_RE.format(c="value_hash"), name=op.f("ck_contact_checks_value_hash")
        ),
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("import_id", sa.Uuid(), nullable=False),
        sa.Column("status", enum("job_status"), server_default="QUEUED", nullable=False),
        sa.Column("options", pg.JSONB(), nullable=False),
        sa.Column("max_companies", sa.Integer(), nullable=True),
        sa.Column("budget_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("reserved_usd", sa.Numeric(12, 6), server_default=sa.text("0"), nullable=False),
        sa.Column("spent_usd", sa.Numeric(12, 6), server_default=sa.text("0"), nullable=False),
        sa.Column("counters", pg.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=True),
        sa.Column("seed_cursor", sa.String(14), nullable=True),
        sa.Column("seeded_at", TS, nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("started_at", TS, nullable=True),
        sa.Column("finished_at", TS, nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_jobs_idempotency_key")),
        sa.ForeignKeyConstraint(
            ["import_id"],
            ["imports.id"],
            name=op.f("fk_jobs_import_id_imports"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "budget_usd >= 0 AND reserved_usd >= 0 AND spent_usd >= 0",
            name=op.f("ck_jobs_money"),
        ),
        sa.CheckConstraint(
            "max_companies IS NULL OR max_companies > 0", name=op.f("ck_jobs_max_companies")
        ),
    )
    op.create_index(op.f("ix_jobs_status"), "jobs", ["status"])
    op.create_index(op.f("ix_jobs_import_id"), "jobs", ["import_id"])

    op.create_table(
        "job_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("company_id", sa.Uuid(), nullable=False),
        sa.Column("step", enum("step"), nullable=False),
        sa.Column("status", enum("job_item_status"), server_default="PENDING", nullable=False),
        sa.Column("priority", sa.SmallInteger(), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("next_retry_at", TS, nullable=True),
        sa.Column("locked_until", TS, nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_items")),
        sa.UniqueConstraint(
            "job_id", "company_id", "step", name=op.f("uq_job_items_job_id_company_id_step")
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name=op.f("fk_job_items_job_id_jobs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name=op.f("fk_job_items_company_id_companies"),
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("attempt_count >= 0", name=op.f("ck_job_items_attempt")),
        sa.CheckConstraint("priority BETWEEN 0 AND 5", name=op.f("ck_job_items_priority")),
    )
    op.create_index(op.f("ix_job_items_status_next_retry_at"), "job_items", ["status", "next_retry_at"])
    op.create_index(
        "ix_job_items_claim",
        "job_items",
        ["job_id", "status", sa.text("priority DESC"), "seq"],
    )

    op.create_table(
        "provider_usage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("operation", sa.Text(), nullable=False),
        sa.Column("units", sa.Integer(), nullable=False),
        sa.Column("estimated_cost_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("actual_cost_usd", sa.Numeric(12, 6), nullable=True),
        sa.Column(
            "metadata_minimized", pg.JSONB(), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provider_usage")),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name=op.f("fk_provider_usage_job_id_jobs"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint("units >= 0", name=op.f("ck_provider_usage_units")),
        sa.CheckConstraint(
            "estimated_cost_usd >= 0 AND (actual_cost_usd IS NULL OR actual_cost_usd >= 0)",
            name=op.f("ck_provider_usage_costs"),
        ),
    )
    op.create_index(
        op.f("ix_provider_usage_job_id_provider_operation"),
        "provider_usage",
        ["job_id", "provider", "operation"],
    )
    op.create_index(op.f("ix_provider_usage_created_at"), "provider_usage", ["created_at"])

    op.create_table(
        "suppression_list",
        sa.Column("type", enum("contact_type"), nullable=False),
        sa.Column("value_hash", sa.CHAR(64), nullable=False),
        sa.Column("reason", enum("suppression_reason"), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.PrimaryKeyConstraint("type", "value_hash", name=op.f("pk_suppression_list")),
        sa.CheckConstraint(
            HASH_RE.format(c="value_hash"), name=op.f("ck_suppression_list_value_hash")
        ),
    )


def downgrade() -> None:
    for table in (
        "suppression_list",
        "provider_usage",
        "job_items",
        "jobs",
        "contact_checks",
        "contacts",
    ):
        op.drop_table(table)
    op.drop_table("company_domain_evidence")
    op.drop_table("evidence")
    op.drop_table("company_domains")
    op.drop_table("domains")
    op.drop_table("registry_records")
    op.drop_table("companies")
    op.drop_table("imports")
    for name in reversed(ENUMS):
        op.execute(f"DROP TYPE IF EXISTS {name}")
