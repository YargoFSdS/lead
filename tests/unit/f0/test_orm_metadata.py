"""Metadados do ORM (spec 00 §5.6): sem banco."""

from sqlalchemy import BigInteger, CheckConstraint, Enum, String, UniqueConstraint

from app.repositories.models import NAMING, Base

EXPECTED_COLUMNS: dict[str, set[str]] = {
    "imports": {
        "id", "kind", "filename", "sha256", "status", "row_count",
        "accepted_count", "rejected_count", "rejected_report", "created_at",
    },
    "companies": {
        "id", "cnpj", "cnpj_root", "is_head", "legal_name", "trade_name", "city",
        "state", "eligibility", "domain_state", "domain_state_at", "last_search_at",
        "import_id", "created_at", "updated_at",
    },
    "registry_records": {
        "cnpj", "status", "status_date", "is_head", "legal_nature_code", "cnae_main",
        "email_domain", "email_domain_kind", "email_domain_root_count", "snapshot",
        "loaded_at",
    },
    "domains": {
        "id", "fqdn", "registrable_domain", "dns_status", "mx_status", "catch_all",
        "needs_js", "is_shared", "shared_reason", "checked_at", "crawled_at",
    },
    "company_domains": {
        "id", "company_id", "domain_id", "kind", "status", "source", "decided_by",
        "inherited", "rule_version", "confidence", "reasons", "checked_at",
        "created_at", "updated_at", "evidence_seq_at_decision",
    },
    "evidence": {
        "id", "domain_id", "company_id", "source_type", "kind", "source_url",
        "captured_at", "excerpt", "content_hash",
    },
    "company_domain_evidence": {"company_domain_id", "evidence_id", "seq"},
    "contacts": {
        "id", "company_id", "domain_id", "type", "normalized_value", "value_hash",
        "department", "department_confidence", "rule_id", "origin", "looks_personal",
        "deobfuscated", "evidence_id", "first_seen_at", "last_seen_at",
    },
    "contact_checks": {
        "type", "value_hash", "status", "line_type", "provider", "checked_at",
        "expires_at", "metadata_minimized",
    },
    "jobs": {
        "id", "import_id", "status", "options", "max_companies", "budget_usd",
        "reserved_usd", "spent_usd", "counters", "idempotency_key", "seed_cursor",
        "seeded_at", "created_at", "started_at", "finished_at",
    },
    "job_items": {
        "id", "job_id", "company_id", "step", "status", "priority", "seq",
        "attempt_count", "next_retry_at", "locked_until", "error_code", "created_at",
        "updated_at",
    },
    "provider_usage": {
        "id", "job_id", "provider", "operation", "units", "estimated_cost_usd",
        "actual_cost_usd", "metadata_minimized", "created_at",
    },
    "suppression_list": {"type", "value_hash", "reason", "created_at"},
}  # fmt: skip


def _names(table: str, kind: type) -> set[str]:
    t = Base.metadata.tables[table]
    return {str(c.name) for c in t.constraints if isinstance(c, kind)}


def test_naming_convention() -> None:
    assert Base.metadata.naming_convention == NAMING


def test_tables_and_columns() -> None:
    for name, cols in EXPECTED_COLUMNS.items():
        assert {c.name for c in Base.metadata.tables[name].columns} == cols, name


def test_thirteen_tables() -> None:
    assert len(Base.metadata.tables) == 13
    assert set(Base.metadata.tables) == set(EXPECTED_COLUMNS)


def test_companies_unique_cnpj() -> None:
    assert "uq_companies_cnpj" in _names("companies", UniqueConstraint)


def test_unique_constraints() -> None:
    assert "uq_imports_kind_sha256" in _names("imports", UniqueConstraint)
    assert "uq_domains_fqdn" in _names("domains", UniqueConstraint)
    assert "uq_jobs_idempotency_key" in _names("jobs", UniqueConstraint)
    assert "uq_job_items_job_id_company_id_step" in _names("job_items", UniqueConstraint)
    assert "uq_company_domains_company_id_domain_id_kind" in _names(
        "company_domains", UniqueConstraint
    )


HASH64 = "~ '^[0-9a-f]{64}$'"
CNPJ_RE = "cnpj ~ '^[0-9A-Z]{12}[0-9]{2}$'"
# spec 00 §5.6: nome curto do CHECK -> texto
SPEC_CHECKS: dict[str, dict[str, str]] = {
    "imports": {
        "counts": "row_count >= 0 AND accepted_count >= 0 AND rejected_count >= 0",
        "sha256": f"sha256 {HASH64}",
    },
    "companies": {
        "cnpj_format": CNPJ_RE,
        "cnpj_root": "cnpj_root = left(cnpj, 8)",
        "is_head": "is_head = (substr(cnpj, 9, 4) = '0001')",
        "state": "state IS NULL OR state ~ '^[A-Z]{2}$'",
    },
    "registry_records": {
        "cnpj_format": CNPJ_RE,
        "snapshot": "snapshot ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'",
        "email_domain": "email_domain IS NULL OR email_domain = lower(email_domain)",
        "email_kind": "(email_domain IS NULL) = (email_domain_kind IS NULL)",
        "root_count": "email_domain_root_count IS NULL OR email_domain_root_count >= 0",
    },
    "domains": {
        "fqdn_lower": "fqdn = lower(fqdn)",
        "registrable_lower": "registrable_domain = lower(registrable_domain)",
        "shared": "is_shared = (shared_reason IS NOT NULL)",
    },
    "company_domains": {
        "confidence": "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
        "decided": "(status = 'CANDIDATE') = (decided_by IS NULL)",
    },
    "evidence": {
        "excerpt_len": "char_length(excerpt) <= 300",
        "content_hash": f"content_hash {HASH64}",
    },
    "company_domain_evidence": {},
    "contacts": {
        "one_owner": "num_nonnulls(company_id, domain_id) = 1",
        "origin_owner": "(origin IN ('IMPORT', 'REGISTRY')) = (company_id IS NOT NULL)",
        "value_hash": f"value_hash {HASH64}",
        "dept_confidence": (
            "department_confidence IS NULL OR (department_confidence >= 0 "
            "AND department_confidence <= 1)"
        ),
    },
    "contact_checks": {
        "status_by_type": (
            "(type = 'EMAIL' AND status IN ('NOT_CHECKED','SYNTAX_INVALID','DOMAIN_INVALID',"
            "'DELIVERABLE','UNDELIVERABLE','CATCH_ALL','UNKNOWN','TEMPORARY_ERROR')) "
            "OR (type = 'PHONE' AND status IN ('INVALID','FORMAT_VALID','UNKNOWN'))"
        ),
        "line_type": "type = 'PHONE' OR line_type IS NULL",
        "value_hash": f"value_hash {HASH64}",
    },
    "jobs": {
        "money": "budget_usd >= 0 AND reserved_usd >= 0 AND spent_usd >= 0",
        "max_companies": "max_companies IS NULL OR max_companies > 0",
    },
    "job_items": {"attempt": "attempt_count >= 0", "priority": "priority BETWEEN 0 AND 5"},
    "provider_usage": {
        "units": "units >= 0",
        "costs": "estimated_cost_usd >= 0 AND (actual_cost_usd IS NULL OR actual_cost_usd >= 0)",
    },
    "suppression_list": {"value_hash": f"value_hash {HASH64}"},
}


def _norm(sql: str) -> str:
    return " ".join(sql.split())


def test_checks_named_and_text() -> None:
    assert set(SPEC_CHECKS) == set(EXPECTED_COLUMNS)
    for table, spec in SPEC_CHECKS.items():
        checks = {
            str(c.name): _norm(str(c.sqltext))
            for c in Base.metadata.tables[table].constraints
            if isinstance(c, CheckConstraint)
        }
        expected = {f"ck_{table}_{short}": _norm(text) for short, text in spec.items()}
        assert checks == expected, table


def test_indexes() -> None:
    def idx(t: str) -> dict[str, tuple[bool, str | None]]:
        return {
            str(i.name): (
                bool(i.unique),
                str(i.dialect_options["postgresql"]["where"])
                if i.dialect_options["postgresql"]["where"] is not None
                else None,
            )
            for i in Base.metadata.tables[t].indexes
        }

    assert set(idx("companies")) == {
        "ix_companies_cnpj_root",
        "ix_companies_domain_state_eligibility",
        "ix_companies_import_id_cnpj",
    }
    assert set(idx("registry_records")) == {"ix_registry_records_email_domain"}
    assert set(idx("domains")) == {"ix_domains_registrable_domain"}
    cd = idx("company_domains")
    assert set(cd) == {"ix_company_domains_domain_id", "ix_company_domains_review"}
    assert cd["ix_company_domains_review"][1] == "status = 'REVIEW_REQUIRED'"
    ev = idx("evidence")
    assert set(ev) == {
        "ix_evidence_domain_id",
        "ix_evidence_company_id",
        "uq_evidence_domain_hash",
        "uq_evidence_company_hash",
    }
    assert ev["uq_evidence_domain_hash"] == (True, "company_id IS NULL")
    assert ev["uq_evidence_company_hash"] == (True, "company_id IS NOT NULL")
    assert set(idx("company_domain_evidence")) == {"ix_company_domain_evidence_evidence_id"}
    ct = idx("contacts")
    assert set(ct) == {
        "uq_contacts_company_value",
        "uq_contacts_domain_value",
        "ix_contacts_type_value_hash",
    }
    assert ct["uq_contacts_company_value"] == (True, "company_id IS NOT NULL")
    assert ct["uq_contacts_domain_value"] == (True, "domain_id IS NOT NULL")
    assert set(idx("contact_checks")) == set()
    assert set(idx("jobs")) == {"ix_jobs_status", "ix_jobs_import_id"}
    assert set(idx("job_items")) == {"ix_job_items_status_next_retry_at", "ix_job_items_claim"}
    assert set(idx("provider_usage")) == {
        "ix_provider_usage_job_id_provider_operation",
        "ix_provider_usage_created_at",
    }
    assert set(idx("suppression_list")) == set()


def test_partial_indexes_where_and_uniqueness() -> None:
    found = {
        str(i.name): (bool(i.unique), _norm(str(i.dialect_options["postgresql"]["where"])))
        for t in Base.metadata.tables.values()
        for i in t.indexes
        if i.dialect_options["postgresql"]["where"] is not None
    }
    assert found == {
        "ix_company_domains_review": (False, "status = 'REVIEW_REQUIRED'"),
        "uq_evidence_domain_hash": (True, "company_id IS NULL"),
        "uq_evidence_company_hash": (True, "company_id IS NOT NULL"),
        "uq_contacts_company_value": (True, "company_id IS NOT NULL"),
        "uq_contacts_domain_value": (True, "domain_id IS NOT NULL"),
    }


def test_foreign_keys_ondelete() -> None:
    def fks(t: str) -> dict[str, str | None]:
        return {str(fk.parent.name): fk.ondelete for fk in Base.metadata.tables[t].foreign_keys}

    assert fks("companies") == {"import_id": "RESTRICT"}
    assert fks("company_domains") == {"company_id": "CASCADE", "domain_id": "CASCADE"}
    assert fks("evidence") == {"domain_id": "CASCADE", "company_id": "CASCADE"}
    assert fks("company_domain_evidence") == {
        "company_domain_id": "CASCADE",
        "evidence_id": "CASCADE",
    }
    assert fks("contacts") == {
        "company_id": "CASCADE",
        "domain_id": "CASCADE",
        "evidence_id": "SET NULL",
    }
    assert fks("jobs") == {"import_id": "RESTRICT"}
    assert fks("job_items") == {"job_id": "CASCADE", "company_id": "CASCADE"}
    assert fks("provider_usage") == {"job_id": "SET NULL"}
    assert fks("contact_checks") == {}
    assert fks("suppression_list") == {}


def test_enum_types_native() -> None:
    expected = {
        ("imports", "kind"): "import_kind",
        ("imports", "status"): "import_status",
        ("companies", "eligibility"): "eligibility",
        ("companies", "domain_state"): "company_domain_state",
        ("registry_records", "status"): "registry_status",
        ("registry_records", "email_domain_kind"): "email_domain_kind",
        ("domains", "dns_status"): "dns_status",
        ("domains", "mx_status"): "mx_status",
        ("domains", "shared_reason"): "shared_reason",
        ("company_domains", "kind"): "domain_link_kind",
        ("company_domains", "status"): "domain_link_status",
        ("company_domains", "source"): "domain_source",
        ("company_domains", "decided_by"): "decided_by",
        ("evidence", "source_type"): "evidence_source_type",
        ("evidence", "kind"): "evidence_kind",
        ("contacts", "type"): "contact_type",
        ("contacts", "department"): "department",
        ("contacts", "origin"): "contact_origin",
        ("contact_checks", "type"): "contact_type",
        ("contact_checks", "line_type"): "phone_line_type",
        ("jobs", "status"): "job_status",
        ("job_items", "step"): "step",
        ("job_items", "status"): "job_item_status",
        ("suppression_list", "type"): "contact_type",
        ("suppression_list", "reason"): "suppression_reason",
    }
    for (table, col), type_name in expected.items():
        t = Base.metadata.tables[table].c[col].type
        assert isinstance(t, Enum), (table, col)
        assert t.name == type_name, (table, col)
        assert t.native_enum, (table, col)


def test_pks_and_defaults() -> None:
    t = Base.metadata.tables
    assert [c.name for c in t["company_domain_evidence"].primary_key] == [
        "company_domain_id",
        "evidence_id",
    ]
    assert [c.name for c in t["registry_records"].primary_key] == ["cnpj"]
    assert str(t["imports"].c.row_count.server_default.arg) == "0"  # type: ignore[union-attr]
    assert t["companies"].c.created_at.server_default is None
    assert t["domains"].c.catch_all.nullable is True


def test_job_items_seq_identity() -> None:
    seq = Base.metadata.tables["job_items"].c.seq
    assert isinstance(seq.type, BigInteger)
    assert seq.identity is not None
    assert seq.identity.always is True
    assert seq.nullable is False


def test_adr7_colunas_de_sequencia_da_evidencia() -> None:
    seq = Base.metadata.tables["company_domain_evidence"].c.seq
    assert isinstance(seq.type, BigInteger)
    assert seq.identity is not None
    assert seq.identity.always is True
    assert seq.nullable is False
    at_decision = Base.metadata.tables["company_domains"].c.evidence_seq_at_decision
    assert isinstance(at_decision.type, BigInteger)
    assert at_decision.nullable is True


def test_contacts_flags_default_false() -> None:
    c = Base.metadata.tables["contacts"].c
    for name in ("looks_personal", "deobfuscated"):
        assert c[name].nullable is False
        assert str(c[name].server_default.arg) == "false"  # type: ignore[union-attr]
    assert str(c.department.server_default.arg) == "UNKNOWN"  # type: ignore[union-attr]


def test_contact_checks_status_is_varchar_20() -> None:
    t = Base.metadata.tables["contact_checks"]
    status = t.c.status.type
    assert isinstance(status, String)
    assert not isinstance(status, Enum)
    assert status.length == 20
    assert [c.name for c in t.primary_key] == ["type", "value_hash"]
    assert [c.name for c in Base.metadata.tables["suppression_list"].primary_key] == [
        "type",
        "value_hash",
    ]


def test_jobs_seed_cursor_varchar_14() -> None:
    t = Base.metadata.tables["jobs"]
    assert isinstance(t.c.seed_cursor.type, String)
    assert t.c.seed_cursor.type.length == 14
    assert t.c.seed_cursor.nullable is True
    assert str(t.c.reserved_usd.server_default.arg) == "0"  # type: ignore[union-attr]
    assert str(t.c.status.server_default.arg) == "QUEUED"  # type: ignore[union-attr]
    assert t.c.options.server_default is None
    assert Base.metadata.tables["job_items"].c.priority.type.__class__.__name__ == "SmallInteger"
