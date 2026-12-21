"""Metadados do ORM (spec 00 §5.6): sem banco."""

from sqlalchemy import CheckConstraint, Enum, UniqueConstraint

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
        "created_at", "updated_at",
    },
    "evidence": {
        "id", "domain_id", "company_id", "source_type", "kind", "source_url",
        "captured_at", "excerpt", "content_hash",
    },
    "company_domain_evidence": {"company_domain_id", "evidence_id"},
}  # fmt: skip


def _names(table: str, kind: type) -> set[str]:
    t = Base.metadata.tables[table]
    return {str(c.name) for c in t.constraints if isinstance(c, kind)}


def test_naming_convention() -> None:
    assert Base.metadata.naming_convention == NAMING


def test_tables_and_columns() -> None:
    for name, cols in EXPECTED_COLUMNS.items():
        assert {c.name for c in Base.metadata.tables[name].columns} == cols, name


def test_contacts_not_yet() -> None:
    assert "contacts" not in Base.metadata.tables
    assert set(Base.metadata.tables) == set(EXPECTED_COLUMNS)


def test_companies_unique_cnpj() -> None:
    assert "uq_companies_cnpj" in _names("companies", UniqueConstraint)


def test_unique_constraints() -> None:
    assert "uq_imports_kind_sha256" in _names("imports", UniqueConstraint)
    assert "uq_domains_fqdn" in _names("domains", UniqueConstraint)
    assert "uq_company_domains_company_id_domain_id_kind" in _names(
        "company_domains", UniqueConstraint
    )


def test_checks_named() -> None:
    checks = {t: _names(t, CheckConstraint) for t in EXPECTED_COLUMNS}
    assert len(checks["companies"]) == 4
    assert len(checks["registry_records"]) == 5
    assert len(checks["domains"]) == 3
    assert len(checks["company_domains"]) == 2
    assert len(checks["evidence"]) == 2
    assert len(checks["imports"]) == 2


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
