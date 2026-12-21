"""Testes [db] dos repositórios que vão além dos cenários (spec 00 §5.7); síncronos, com `run`."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, BudgetExceededError, PermanentError, RetryableError
from app.core.hashing import value_hash
from app.domain.constants import (
    JOB_ITEM_LEASE_SECONDS,
    REJECTED_REPORT_MAX_ENTRIES,
    STEP_PRIORITY,
)
from app.domain.deps import Deps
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
    EmailCheckStatus,
    EmailDomainKind,
    EvidenceKind,
    EvidenceSourceType,
    ImportKind,
    ImportStatus,
    JobItemStatus,
    JobStatus,
    MxStatus,
    PhoneCheckStatus,
    PhoneLineType,
    RegistryStatus,
    SharedReason,
    Step,
    StepOutcome,
    SuppressionReason,
)
from app.domain.models import JobOptions, StepResult
from app.providers.fakes import FakeStepHandler
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import evidence as evidence_repo
from app.repositories import imports as imports_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories import provider_usage as usage_repo
from app.repositories import registry as registry_repo
from app.repositories import suppression as suppression_repo
from app.repositories.models import (
    CompanyDomainEvidenceRow,
    CompanyDomainRow,
    CompanyRow,
    ContactCheckRow,
    ContactRow,
    DomainRow,
    EvidenceRow,
    ImportRow,
    JobItemRow,
    JobRow,
    ProviderUsageRow,
    SuppressionRow,
)
from app.repositories.types import (
    CompanyUpsert,
    ContactCheckUpsert,
    ContactUpsert,
    EvidenceCreate,
    JobCreate,
    LinkDecision,
    LinkProposal,
    ProviderUsageCreate,
    RegistryRecordUpsert,
)
from app.worker import runner as runner_mod
from app.worker.job_state import cancel_job
from app.worker.runner import run_until_idle
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory

SHA = hashlib.sha256(b"arquivo").hexdigest()


def _create(run: Callable[..., Any], s: AsyncSession, kind: ImportKind = ImportKind.COMPANIES):
    return run(imports_repo.create_import(s, kind=kind, filename="a.csv", sha256=SHA, now=TEST_NOW))


def test_create_import_idempotente(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    first_id, created = _create(run, db_session)
    second_id, created_again = _create(run, db_session)
    assert created is True
    assert (second_id, created_again) == (first_id, False)
    row = run(imports_repo.get_import(db_session, first_id))
    assert row is not None
    assert row.status == ImportStatus.PROCESSING
    assert run(imports_repo.get_import_by_sha256(db_session, kind=ImportKind.COMPANIES, sha256=SHA))
    assert (
        run(
            imports_repo.get_import_by_sha256(
                db_session, kind=ImportKind.REVIEW_DECISIONS, sha256=SHA
            )
        )
        is None
    )
    other_id, other_created = _create(run, db_session, ImportKind.REVIEW_DECISIONS)
    assert other_created is True
    assert other_id != first_id


def test_reopen_import_zera_e_preserva_created_at(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    import_id, _ = _create(run, db_session)
    run(
        imports_repo.finish_import(
            db_session,
            import_id,
            status=ImportStatus.COMPLETED,
            row_count=3,
            accepted_count=2,
            rejected_count=1,
            rejected_report=[{"line": 2, "reason": "IMPORT_X"}],
        )
    )
    run(imports_repo.reopen_import(db_session, import_id, filename="b.csv"))
    row = run(imports_repo.get_import(db_session, import_id))
    assert row is not None
    assert row.status == ImportStatus.PROCESSING
    assert (row.row_count, row.accepted_count, row.rejected_count) == (0, 0, 0)
    assert row.rejected_report == []
    assert row.filename == "b.csv"
    assert row.created_at == TEST_NOW


def _finish(run: Callable[..., Any], s: AsyncSession, import_id: Any, report: Any) -> None:
    run(
        imports_repo.finish_import(
            s,
            import_id,
            status=ImportStatus.FAILED,
            row_count=0,
            accepted_count=0,
            rejected_count=0,
            rejected_report=report,
        )
    )


def test_finish_import_aceita_erro_do_arquivo(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    import_id, _ = _create(run, db_session)
    _finish(run, db_session, import_id, [{"line": 0, "reason": "IMPORT_X"}])
    row = run(imports_repo.get_import(db_session, import_id))
    assert isinstance(row, ImportRow)
    assert row.status == ImportStatus.FAILED
    assert row.rejected_report == [{"line": 0, "reason": "IMPORT_X"}]


@pytest.mark.parametrize(
    "entry",
    [
        {"line": 1, "reason": "IMPORT_X", "extra": 1},
        {"line": 1},
        {"line": -1, "reason": "IMPORT_X"},
        {"line": "1", "reason": "IMPORT_X"},
        {"line": True, "reason": "IMPORT_X"},
        {"line": 1, "reason": "minusculo"},
        {"line": 1, "reason": 7},
        {"line": 1, "reason": "A" * 65},
    ],
)
def test_finish_import_recusa_relatorio_invalido(
    db_session: AsyncSession, run: Callable[..., Any], entry: dict[str, Any]
) -> None:
    import_id, _ = _create(run, db_session)
    with pytest.raises(ValueError, match=r"relatório|`line`|`reason`"):
        _finish(run, db_session, import_id, [entry])


def test_finish_import_trunca_o_relatorio(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    import_id, _ = _create(run, db_session)
    report = [{"line": i, "reason": "IMPORT_X"} for i in range(REJECTED_REPORT_MAX_ENTRIES + 1)]
    _finish(run, db_session, import_id, report)
    row = run(imports_repo.get_import(db_session, import_id))
    assert row is not None
    assert len(row.rejected_report) == REJECTED_REPORT_MAX_ENTRIES


# --- companies (F0-24; R16, R15) ---


def _import_id(run: Callable[..., Any], s: AsyncSession) -> Any:
    return _create(run, s)[0]


def _up(import_id: Any, cnpj: str, **kw: Any) -> CompanyUpsert:
    return CompanyUpsert(cnpj=cnpj, import_id=import_id, **kw)


def test_upsert_company_novo_e_regravado(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    imp = _import_id(run, db_session)
    cnpj = cnpj_factory.numeric(order="0002")
    cid, created = run(
        companies_repo.upsert_company(
            db_session, _up(imp, cnpj, legal_name="A", city="Niterói", state="RJ"), now=TEST_NOW
        )
    )
    assert created is True
    row = run(companies_repo.get_company(db_session, cid))
    assert row is not None
    assert (row.cnpj_root, row.is_head) == (cnpj[:8], False)
    assert row.eligibility == Eligibility.PENDING
    run(companies_repo.set_eligibility(db_session, cid, Eligibility.ELIGIBLE, now=TEST_NOW))
    imp2, _ = _create(run, db_session, ImportKind.REVIEW_DECISIONS)
    later = TEST_NOW.replace(hour=15)
    cid2, created2 = run(
        companies_repo.upsert_company(
            db_session, _up(imp2, cnpj, legal_name="", trade_name="T"), now=later
        )
    )
    assert (cid2, created2) == (cid, False)
    row = run(companies_repo.get_company_by_cnpj(db_session, cnpj))
    assert row is not None
    assert (row.legal_name, row.city, row.state, row.trade_name) == ("A", "Niterói", "RJ", "T")
    assert (row.import_id, row.updated_at, row.created_at) == (imp2, later, TEST_NOW)
    assert row.eligibility == Eligibility.ELIGIBLE
    assert run(companies_repo.get_company_by_cnpj(db_session, "00000000000000")) is None


def test_bulk_upsert_companies(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    imp = _import_id(run, db_session)
    first = cnpj_factory.numeric()
    run(companies_repo.upsert_company(db_session, _up(imp, first, city="X"), now=TEST_NOW))
    rows = [_up(imp, first), _up(imp, cnpj_factory.numeric(), city="Y")]
    result = run(companies_repo.bulk_upsert_companies(db_session, rows, now=TEST_NOW))
    assert (result.created, result.updated) == (1, 1)
    kept = run(companies_repo.get_company_by_cnpj(db_session, first))
    assert kept is not None
    assert kept.city == "X"
    assert run(companies_repo.count_companies(db_session, imp)) == 2
    empty = run(companies_repo.bulk_upsert_companies(db_session, [], now=TEST_NOW))
    assert (empty.created, empty.updated) == (0, 0)


def test_bulk_upsert_companies_recusa_excesso_e_repetidos(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    imp = _import_id(run, db_session)
    base = cnpj_factory.numeric()
    with pytest.raises(ValueError, match="CNPJ repetido"):
        run(companies_repo.bulk_upsert_companies(db_session, [_up(imp, base)] * 2, now=TEST_NOW))
    with pytest.raises(ValueError, match="no máximo"):
        run(companies_repo.bulk_upsert_companies(db_session, [_up(imp, base)] * 1001, now=TEST_NOW))


def test_set_domain_state_guarda_do_confirmed(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    imp = _import_id(run, db_session)
    cid, _ = run(
        companies_repo.upsert_company(db_session, _up(imp, cnpj_factory.numeric()), now=TEST_NOW)
    )
    later = TEST_NOW.replace(hour=15)

    def state(at: Any, new: CompanyDomainState, force: bool = False) -> bool:
        return bool(run(companies_repo.set_domain_state(db_session, cid, new, now=at, force=force)))

    def read() -> CompanyRow:
        row = run(companies_repo.get_company(db_session, cid))
        assert row is not None
        return row

    assert state(TEST_NOW, CompanyDomainState.CONFIRMED) is True
    assert state(later, CompanyDomainState.CONFIRMED) is True
    assert read().domain_state_at == TEST_NOW  # não mudou, não regrava
    assert state(later, CompanyDomainState.REVIEW_REQUIRED) is False
    assert read().domain_state == CompanyDomainState.CONFIRMED
    assert state(later, CompanyDomainState.REVIEW_REQUIRED, force=True) is True
    assert (read().domain_state, read().domain_state_at) == (
        CompanyDomainState.REVIEW_REQUIRED,
        later,
    )


def test_mark_searched(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    imp = _import_id(run, db_session)
    cid, _ = run(
        companies_repo.upsert_company(db_session, _up(imp, cnpj_factory.numeric()), now=TEST_NOW)
    )
    run(companies_repo.mark_searched(db_session, cid, now=TEST_NOW))
    row = run(companies_repo.get_company(db_session, cid))
    assert row is not None
    assert row.last_search_at == TEST_NOW


def test_list_companies_for_seeding_ordem_e_cursor(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    imp = _import_id(run, db_session)
    a = cnpj_factory.numeric()
    b = cnpj_factory.numeric()
    expected = sorted(
        [a, cnpj_factory.branch_of(a, "0002"), cnpj_factory.branch_of(a, "0003"), b],
        key=lambda c: (c[:8], c[8:12] != "0001", c),
    )
    shuffled = [expected[2], expected[3], expected[0], expected[1]]
    run(
        companies_repo.bulk_upsert_companies(
            db_session, [_up(imp, c) for c in shuffled], now=TEST_NOW
        )
    )
    assert run(companies_repo.count_companies(db_session, imp)) == 4
    collected: list[str] = []
    cursor = None
    while True:
        page = run(
            companies_repo.list_companies_for_seeding(db_session, imp, after_cnpj=cursor, limit=1)
        )
        if not page:
            break
        collected.append(page[0].cnpj)
        cursor = page[-1].cnpj
    assert collected == expected
    assert expected[0][8:12] == "0001"
    for bad in (0, 1001):
        with pytest.raises(ValueError, match="limit deve"):
            run(
                companies_repo.list_companies_for_seeding(
                    db_session, imp, after_cnpj=None, limit=bad
                )
            )


# --- registry e domains (F0-25; R16, R15) ---


def _rec(cnpj: str, snapshot: str, **kw: Any) -> RegistryRecordUpsert:
    base: dict[str, Any] = {
        "cnpj": cnpj,
        "status": RegistryStatus.ACTIVE,
        "status_date": None,
        "is_head": True,
        "legal_nature_code": None,
        "cnae_main": None,
        "email_domain": None,
        "email_domain_kind": None,
        "snapshot": snapshot,
    }
    return RegistryRecordUpsert(**{**base, **kw})


def test_bulk_upsert_registry_records_respeita_snapshot(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    cnpj = cnpj_factory.numeric()
    s = db_session
    assert run(registry_repo.bulk_upsert_registry_records(s, [_rec(cnpj, "2026-11")], now=TEST_NOW))
    older = _rec(cnpj, "2026-10", status=RegistryStatus.CLOSED)
    assert run(registry_repo.bulk_upsert_registry_records(s, [older], now=TEST_NOW)) == 0
    row = run(registry_repo.get_registry_record(s, cnpj))
    assert row is not None
    assert (row.snapshot, row.status) == ("2026-11", RegistryStatus.ACTIVE)
    newer = _rec(cnpj, "2026-12", status=RegistryStatus.SUSPENDED)
    assert run(registry_repo.bulk_upsert_registry_records(s, [newer], now=TEST_NOW)) == 1
    row = run(registry_repo.get_registry_record(s, cnpj))
    assert row is not None
    assert (row.snapshot, row.status) == ("2026-12", RegistryStatus.SUSPENDED)
    assert run(registry_repo.get_registry_record(s, "00000000000000")) is None


def test_bulk_upsert_registry_records_vazio_e_excesso(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    assert run(registry_repo.bulk_upsert_registry_records(db_session, [], now=TEST_NOW)) == 0
    rows = [_rec(cnpj_factory.numeric(), "2026-11")] * 1001
    with pytest.raises(ValueError, match="no máximo"):
        run(registry_repo.bulk_upsert_registry_records(db_session, rows, now=TEST_NOW))


def test_set_email_domain_stats(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    a, b, c = (cnpj_factory.numeric() for _ in range(3))
    corp = {"email_domain": "empresa.example", "email_domain_kind": EmailDomainKind.CORPORATE}
    rows = [_rec(a, "2026-11", **corp), _rec(b, "2026-11", **corp), _rec(c, "2026-11")]
    run(registry_repo.bulk_upsert_registry_records(db_session, rows, now=TEST_NOW))
    count = run(
        registry_repo.set_email_domain_stats(
            db_session,
            email_domain="empresa.example",
            root_count=2,
            kind=EmailDomainKind.FREE_PROVIDER,
        )
    )
    assert count == 2
    row = run(registry_repo.get_registry_record(db_session, a))
    assert row is not None
    assert (row.email_domain_root_count, row.email_domain_kind) == (
        2,
        EmailDomainKind.FREE_PROVIDER,
    )
    other = run(registry_repo.get_registry_record(db_session, c))
    assert other is not None
    assert other.email_domain_root_count is None


def test_get_or_create_domain(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    first = run(domains_repo.get_or_create_domain(db_session, "https://www.Empresa.Example/x"))
    assert first.fqdn == "empresa.example"
    assert first.registrable_domain == "empresa.example"
    assert first.dns_status == DnsStatus.NOT_CHECKED
    again = run(domains_repo.get_or_create_domain(db_session, "empresa.example"))
    assert again.id == first.id
    sub = run(domains_repo.get_or_create_domain(db_session, "loja.empresa.example"))
    assert (sub.fqdn, sub.registrable_domain) == ("loja.empresa.example", "empresa.example")
    found = run(domains_repo.get_domain_by_fqdn(db_session, "empresa.example"))
    assert found is not None
    assert found.id == first.id
    assert run(domains_repo.get_domain_by_fqdn(db_session, "outro.example")) is None
    with pytest.raises(ValueError, match="invalid fqdn"):
        run(domains_repo.get_or_create_domain(db_session, "localhost"))


def test_atualizacoes_de_dominio(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    s = db_session
    dom = run(domains_repo.get_or_create_domain(s, "empresa.example"))

    def read() -> DomainRow:
        row = run(domains_repo.get_domain_by_fqdn(s, "empresa.example"))
        assert row is not None
        return cast(DomainRow, row)

    run(domains_repo.set_dns_result(s, dom.id, mx_status=MxStatus.HAS_MX, now=TEST_NOW))
    row = read()
    assert (row.mx_status, row.dns_status, row.checked_at) == (
        MxStatus.HAS_MX,
        DnsStatus.NOT_CHECKED,
        TEST_NOW,
    )
    later = TEST_NOW.replace(hour=15)
    run(domains_repo.set_dns_result(s, dom.id, dns_status=DnsStatus.RESOLVES, now=later))
    row = read()
    assert (row.mx_status, row.dns_status, row.checked_at) == (
        MxStatus.HAS_MX,
        DnsStatus.RESOLVES,
        later,
    )
    run(domains_repo.set_catch_all(s, dom.id, True))
    assert read().catch_all is True
    run(domains_repo.set_catch_all(s, dom.id, None))
    assert read().catch_all is None
    assert read().needs_js is False
    run(domains_repo.mark_needs_js(s, dom.id))
    assert read().needs_js is True
    assert read().crawled_at is None
    run(domains_repo.mark_crawled(s, dom.id, now=TEST_NOW))
    assert read().crawled_at == TEST_NOW


# --- F0-27: vínculos e evidência (R16) ---


def _link_setup(
    run: Callable[..., Any],
    s: AsyncSession,
    make_company: Callable[..., CompanyRow],
    fqdn: str = "empresa.example",
) -> tuple[Any, Any]:
    company = make_company()
    domain = run(domains_repo.get_or_create_domain(s, fqdn))
    return company.id, domain.id


def _proposal(company_id: Any, domain_id: Any, source: DomainSource) -> LinkProposal:
    return LinkProposal(
        company_id=company_id, domain_id=domain_id, kind=DomainLinkKind.WEBSITE, source=source
    )


def test_propose_link_novo_e_origem_mais_forte(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    first = run(
        links_repo.propose_link(
            db_session, _proposal(cid, did, DomainSource.HEURISTIC), now=TEST_NOW
        )
    )
    link = run(links_repo.get_link(db_session, cid, did, DomainLinkKind.WEBSITE))
    assert link is not None
    assert link.id == first
    assert (link.status, link.decided_by) == (DomainLinkStatus.CANDIDATE, None)
    weaker = run(
        links_repo.propose_link(db_session, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )
    assert weaker == first
    link = run(links_repo.get_link(db_session, cid, did, DomainLinkKind.WEBSITE))
    assert link is not None
    assert link.source == DomainSource.HEURISTIC
    run(
        links_repo.propose_link(
            db_session, _proposal(cid, did, DomainSource.INFORMED), now=TEST_NOW
        )
    )
    link = run(links_repo.get_link(db_session, cid, did, DomainLinkKind.WEBSITE))
    assert link is not None
    assert link.source == DomainSource.INFORMED
    assert run(links_repo.get_link_by_id(db_session, first, for_update=True)) is not None
    assert run(links_repo.get_link_by_id(db_session, uuid.uuid4())) is None


def test_propose_link_nao_desfaz_decisao(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    link_id = run(
        links_repo.propose_link(db_session, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )
    run(
        db_session.execute(
            update(CompanyDomainRow)
            .where(CompanyDomainRow.id == link_id)
            .values(status=DomainLinkStatus.CONFIRMED, decided_by=DecidedBy.RULE)
        )
    )
    run(
        links_repo.propose_link(
            db_session, _proposal(cid, did, DomainSource.INFORMED), now=TEST_NOW
        )
    )
    link = run(links_repo.get_link_by_id(db_session, link_id))
    assert link is not None
    assert (link.status, link.decided_by) == (DomainLinkStatus.CONFIRMED, DecidedBy.RULE)


def _evidence(domain_id: Any, company_id: Any, excerpt: str = "trecho") -> EvidenceCreate:
    return EvidenceCreate(
        domain_id=domain_id,
        company_id=company_id,
        source_type=EvidenceSourceType.PAGE_TEXT,
        kind=EvidenceKind.CNPJ_EXACT,
        source_url="https://empresa.example/",
        excerpt=excerpt,
        captured_at=TEST_NOW,
    )


def test_add_evidence_deduplica_e_calcula_hash(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    first = run(evidence_repo.add_evidence(db_session, _evidence(did, cid), now=TEST_NOW))
    again = run(evidence_repo.add_evidence(db_session, _evidence(did, cid), now=TEST_NOW))
    assert first == again
    rows = run(db_session.execute(select(EvidenceRow).where(EvidenceRow.domain_id == did))).all()
    assert len(rows) == 1
    expected = hashlib.sha256(b"CNPJ_EXACT\x1fhttps://empresa.example/\x1ftrecho").hexdigest()
    assert rows[0][0].content_hash == expected
    # sem empresa (evidência de contato) é outra chave de unicidade
    no_company = run(evidence_repo.add_evidence(db_session, _evidence(did, None), now=TEST_NOW))
    assert no_company != first
    assert (
        run(evidence_repo.add_evidence(db_session, _evidence(did, None), now=TEST_NOW))
        == no_company
    )
    assert run(evidence_repo.add_evidence(db_session, _evidence(did, cid, "x" * 300), now=TEST_NOW))
    with pytest.raises(ValueError, match="excerpt"):
        run(evidence_repo.add_evidence(db_session, _evidence(did, cid, "x" * 301), now=TEST_NOW))


def test_attach_evidence_repetido(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    link_id = run(
        links_repo.propose_link(db_session, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )
    ev = run(evidence_repo.add_evidence(db_session, _evidence(did, cid), now=TEST_NOW))
    run(links_repo.attach_evidence(db_session, link_id, [ev]))
    run(links_repo.attach_evidence(db_session, link_id, [ev]))
    run(links_repo.attach_evidence(db_session, link_id, []))
    rows = run(
        db_session.execute(
            select(CompanyDomainEvidenceRow).where(
                CompanyDomainEvidenceRow.company_domain_id == link_id
            )
        )
    ).all()
    assert len(rows) == 1


def _set_link(
    run: Callable[..., Any],
    s: AsyncSession,
    link_id: Any,
    status: DomainLinkStatus,
) -> None:
    run(
        s.execute(
            update(CompanyDomainRow)
            .where(CompanyDomainRow.id == link_id)
            .values(status=status, decided_by=DecidedBy.RULE)
        )
    )


def test_recompute_company_domain_state(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    link_id = run(
        links_repo.propose_link(db_session, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )

    def recompute(force: bool = False) -> CompanyDomainState:
        return cast(
            CompanyDomainState,
            run(
                links_repo.recompute_company_domain_state(
                    db_session, cid, now=TEST_NOW, force=force
                )
            ),
        )

    def state() -> CompanyDomainState:
        row = run(companies_repo.get_company(db_session, cid))
        assert row is not None
        return row.domain_state

    start = state()
    assert recompute() == start  # só candidato: mantém
    assert recompute(force=True) == CompanyDomainState.FREE_EXHAUSTED
    run(companies_repo.mark_searched(db_session, cid, now=TEST_NOW))
    assert recompute(force=True) == CompanyDomainState.NOT_FOUND
    _set_link(run, db_session, link_id, DomainLinkStatus.REVIEW_REQUIRED)
    assert recompute() == CompanyDomainState.REVIEW_REQUIRED
    _set_link(run, db_session, link_id, DomainLinkStatus.CONFIRMED)
    assert recompute() == CompanyDomainState.CONFIRMED
    _set_link(run, db_session, link_id, DomainLinkStatus.REJECTED)
    assert recompute() == CompanyDomainState.CONFIRMED  # sem force não sai de CONFIRMED
    assert recompute(force=True) == CompanyDomainState.NOT_FOUND


# --- F0-28: decisão de vínculo e domínio compartilhado (R26, R34) ---

_LATER = TEST_NOW + timedelta(seconds=60)


def _decision(
    cid: Any,
    did: Any,
    status: DomainLinkStatus,
    by: DecidedBy,
    source: DomainSource = DomainSource.HEURISTIC,
) -> LinkDecision:
    return LinkDecision(
        company_id=cid,
        domain_id=did,
        kind=DomainLinkKind.WEBSITE,
        source=source,
        status=status,
        decided_by=by,
        reasons=("R1",),
        confidence=0.5,
    )


def _decide(
    run: Callable[..., Any],
    s: AsyncSession,
    data: LinkDecision,
    now: datetime = TEST_NOW,
    *,
    recompute: bool = True,
) -> bool:
    applied = cast(bool, run(links_repo.decide_link(s, data, now=now)))
    if recompute:
        run(links_repo.recompute_company_domain_state(s, data.company_id, now=now))
    return applied


def _state(
    run: Callable[..., Any],
    s: AsyncSession,
    cid: Any,
    did: Any,
    status: DomainLinkStatus,
    by: DecidedBy,
    now: datetime = TEST_NOW,
) -> Any:
    """Monta o estado pelo caminho que `decide_link` permite (ADR-0007); devolve o id do vínculo."""
    link_id = run(
        links_repo.propose_link(
            s,
            LinkProposal(
                company_id=cid,
                domain_id=did,
                kind=DomainLinkKind.WEBSITE,
                source=DomainSource.HEURISTIC,
            ),
            now=now,
        )
    )
    if by == DecidedBy.LLM:  # o LLM só decide sobre o que a regra pôs em revisão
        assert _decide(
            run, s, _decision(cid, did, DomainLinkStatus.REVIEW_REQUIRED, DecidedBy.RULE), now
        )
    assert _decide(run, s, _decision(cid, did, status, by), now)
    return link_id


def _status(run: Callable[..., Any], s: AsyncSession, cid: Any, did: Any) -> Any:
    link = run(links_repo.get_link(s, cid, did, DomainLinkKind.WEBSITE))
    assert link is not None
    return (link.status, link.decided_by)


def _company_state(run: Callable[..., Any], s: AsyncSession, cid: Any) -> CompanyDomainState:
    row = run(companies_repo.get_company(s, cid))
    assert row is not None
    return cast(CompanyDomainState, row.domain_state)


def test_decide_link_recusa_candidate(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    with pytest.raises(ValueError, match="CANDIDATE"):
        run(
            links_repo.decide_link(
                db_session,
                _decision(cid, did, DomainLinkStatus.CANDIDATE, DecidedBy.RULE),
                now=TEST_NOW,
            )
        )


def test_decide_link_grava_vinculo_novo_e_campos(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    assert _decide(run, db_session, _decision(cid, did, DomainLinkStatus.CONFIRMED, DecidedBy.RULE))
    link = run(links_repo.get_link(db_session, cid, did, DomainLinkKind.WEBSITE))
    assert link is not None
    assert link.evidence_seq_at_decision == 0
    assert link.source == DomainSource.HEURISTIC
    assert link.reasons == ["R1"]
    assert float(link.confidence) == 0.5
    assert link.checked_at == TEST_NOW
    assert _company_state(run, db_session, cid) == CompanyDomainState.CONFIRMED


@pytest.mark.parametrize(
    ("first", "second", "applied"),
    [
        # autoridade LLM < RULE < HUMAN
        (
            (DomainLinkStatus.REJECTED, DecidedBy.HUMAN),
            (DecidedBy.RULE, DomainLinkStatus.CONFIRMED),
            False,
        ),
        (
            (DomainLinkStatus.REJECTED, DecidedBy.HUMAN),
            (DecidedBy.LLM, DomainLinkStatus.CONFIRMED),
            False,
        ),
        (
            (DomainLinkStatus.REJECTED, DecidedBy.RULE),
            (DecidedBy.LLM, DomainLinkStatus.CONFIRMED),
            False,
        ),
        (
            (DomainLinkStatus.CONFIRMED, DecidedBy.RULE),
            (DecidedBy.LLM, DomainLinkStatus.REJECTED),
            False,
        ),
        (
            (DomainLinkStatus.REVIEW_REQUIRED, DecidedBy.LLM),
            (DecidedBy.RULE, DomainLinkStatus.CONFIRMED),
            True,
        ),
        (
            (DomainLinkStatus.REJECTED, DecidedBy.RULE),
            (DecidedBy.HUMAN, DomainLinkStatus.CONFIRMED),
            True,
        ),
        (
            (DomainLinkStatus.REJECTED, DecidedBy.HUMAN),
            (DecidedBy.HUMAN, DomainLinkStatus.CONFIRMED),
            True,
        ),
        (
            (DomainLinkStatus.CONFIRMED, DecidedBy.RULE),
            (DecidedBy.RULE, DomainLinkStatus.REJECTED),
            True,
        ),
        # exceção da zona cinzenta: LLM decide sobre REVIEW_REQUIRED posto por RULE
        (
            (DomainLinkStatus.REVIEW_REQUIRED, DecidedBy.RULE),
            (DecidedBy.LLM, DomainLinkStatus.CONFIRMED),
            True,
        ),
    ],
)
def test_decide_link_autoridade(
    db_session: AsyncSession,
    run: Callable[..., Any],
    make_company: Callable[..., CompanyRow],
    first: tuple[DomainLinkStatus, DecidedBy],
    second: tuple[DecidedBy, DomainLinkStatus],
    applied: bool,
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    _state(run, db_session, cid, did, first[0], first[1])
    result = _decide(run, db_session, _decision(cid, did, second[1], second[0]), _LATER)
    assert result is applied
    expected = (second[1], second[0]) if applied else first
    assert _status(run, db_session, cid, did) == expected


def test_decide_link_source_segue_a_regra_do_propose(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    run(
        links_repo.propose_link(
            db_session, _proposal(cid, did, DomainSource.INFORMED), now=TEST_NOW
        )
    )
    _decide(run, db_session, _decision(cid, did, DomainLinkStatus.CONFIRMED, DecidedBy.RULE))
    link = run(links_repo.get_link(db_session, cid, did, DomainLinkKind.WEBSITE))
    assert link is not None
    assert link.source == DomainSource.INFORMED  # HEURISTIC é mais fraca


def _confirmed_by_llm(
    run: Callable[..., Any], s: AsyncSession, cid: Any, did: Any, now: datetime = TEST_NOW
) -> Any:
    return _state(run, s, cid, did, DomainLinkStatus.CONFIRMED, DecidedBy.LLM, now)


def _evidence_at(did: Any, cid: Any, when: datetime, excerpt: str = "trecho") -> EvidenceCreate:
    return EvidenceCreate(
        domain_id=did,
        company_id=cid,
        source_type=EvidenceSourceType.PAGE_TEXT,
        kind=EvidenceKind.CNPJ_OTHER_ROOT,
        source_url="https://empresa.example/",
        excerpt=excerpt,
        captured_at=when,
    )


def test_decide_link_guarda_do_confirmado_por_ia(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    link_id = _confirmed_by_llm(run, db_session, cid, did)
    demote = _decision(cid, did, DomainLinkStatus.REVIEW_REQUIRED, DecidedBy.RULE)
    # sem evidência
    assert not _decide(run, db_session, demote, _LATER)
    # evidência ligada ANTES da decisão do LLM (seq <= evidence_seq_at_decision) não é nova
    cid_b, did_b = _link_setup(run, db_session, make_company, "antes.example")
    link_b = _state(run, db_session, cid_b, did_b, DomainLinkStatus.REVIEW_REQUIRED, DecidedBy.RULE)
    old = run(
        evidence_repo.add_evidence(
            db_session, _evidence_at(did_b, cid_b, TEST_NOW, "antiga"), now=TEST_NOW
        )
    )
    run(links_repo.attach_evidence(db_session, link_b, [old]))
    assert _decide(
        run, db_session, _decision(cid_b, did_b, DomainLinkStatus.CONFIRMED, DecidedBy.LLM)
    )
    assert not _decide(
        run,
        db_session,
        _decision(cid_b, did_b, DomainLinkStatus.REVIEW_REQUIRED, DecidedBy.RULE),
        _LATER,
    )
    # evidência nova, mas ligada a OUTRO vínculo da mesma empresa, não conta
    other_domain = run(domains_repo.get_or_create_domain(db_session, "outra.example"))
    other_id = run(
        links_repo.propose_link(
            db_session, _proposal(cid, other_domain.id, DomainSource.SEARCH), now=TEST_NOW
        )
    )
    foreign = run(
        evidence_repo.add_evidence(
            db_session, _evidence_at(other_domain.id, cid, TEST_NOW, "outra"), now=TEST_NOW
        )
    )
    run(links_repo.attach_evidence(db_session, other_id, [foreign]))
    assert not _decide(run, db_session, demote, _LATER)
    assert _status(run, db_session, cid, did) == (DomainLinkStatus.CONFIRMED, DecidedBy.LLM)
    assert _company_state(run, db_session, cid) == CompanyDomainState.CONFIRMED
    # evidência nova ligada ao vínculo, depois da decisão: a data de captura não importa
    new = run(
        evidence_repo.add_evidence(
            db_session, _evidence_at(did, cid, TEST_NOW, "nova"), now=TEST_NOW
        )
    )
    run(links_repo.attach_evidence(db_session, link_id, [new]))
    assert _decide(run, db_session, demote, _LATER)
    assert _status(run, db_session, cid, did) == (DomainLinkStatus.REVIEW_REQUIRED, DecidedBy.RULE)
    assert _company_state(run, db_session, cid) == CompanyDomainState.REVIEW_REQUIRED


def test_decide_link_guarda_so_vale_para_regra(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    _confirmed_by_llm(run, db_session, cid, did)
    # RULE confirmando não cai na guarda
    assert _decide(
        run,
        db_session,
        _decision(cid, did, DomainLinkStatus.CONFIRMED, DecidedBy.RULE),
        _LATER,
    )
    # HUMAN rebaixa CONFIRMED por LLM sem evidência; empresa sai de CONFIRMED (R34)
    cid2, did2 = _link_setup(run, db_session, make_company, "humano.example")
    _confirmed_by_llm(run, db_session, cid2, did2)
    assert _decide(
        run,
        db_session,
        _decision(cid2, did2, DomainLinkStatus.REJECTED, DecidedBy.HUMAN),
        _LATER,
        recompute=False,
    )
    assert _company_state(run, db_session, cid2) == CompanyDomainState.FREE_EXHAUSTED


def test_decide_link_recalcula_com_force_ao_sair_de_confirmed(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    run(companies_repo.mark_searched(db_session, cid, now=TEST_NOW))
    assert _decide(run, db_session, _decision(cid, did, DomainLinkStatus.CONFIRMED, DecidedBy.RULE))
    assert _company_state(run, db_session, cid) == CompanyDomainState.CONFIRMED
    # sem recompute explícito: o próprio decide_link tira a empresa de CONFIRMED
    assert _decide(
        run,
        db_session,
        _decision(cid, did, DomainLinkStatus.REJECTED, DecidedBy.RULE),
        _LATER,
        recompute=False,
    )
    assert _company_state(run, db_session, cid) == CompanyDomainState.NOT_FOUND


def test_decide_link_empresa_com_dois_confirmados_continua_confirmed(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    cid, did = _link_setup(run, db_session, make_company)
    other = run(domains_repo.get_or_create_domain(db_session, "outra.example"))
    assert _decide(run, db_session, _decision(cid, did, DomainLinkStatus.CONFIRMED, DecidedBy.RULE))
    assert _decide(
        run, db_session, _decision(cid, other.id, DomainLinkStatus.CONFIRMED, DecidedBy.RULE)
    )
    assert _decide(
        run,
        db_session,
        _decision(cid, did, DomainLinkStatus.REJECTED, DecidedBy.RULE),
        _LATER,
        recompute=False,
    )
    assert _company_state(run, db_session, cid) == CompanyDomainState.CONFIRMED


def test_mark_shared(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    c_rule, did = _link_setup(run, db_session, make_company)
    c_human = make_company(name="Humana").id
    c_cand = make_company(name="Candidata").id
    _decide(run, db_session, _decision(c_rule, did, DomainLinkStatus.CONFIRMED, DecidedBy.RULE))
    _decide(run, db_session, _decision(c_human, did, DomainLinkStatus.CONFIRMED, DecidedBy.HUMAN))
    run(
        links_repo.propose_link(
            db_session, _proposal(c_cand, did, DomainSource.SEARCH), now=TEST_NOW
        )
    )
    affected = run(domains_repo.mark_shared(db_session, did, SharedReason.MANUAL, now=_LATER))
    assert affected == [c_rule]
    assert _status(run, db_session, c_rule, did) == (
        DomainLinkStatus.REVIEW_REQUIRED,
        DecidedBy.RULE,
    )
    link = run(links_repo.get_link(db_session, c_rule, did, DomainLinkKind.WEBSITE))
    assert "DOMAIN_SHARED" in link.reasons
    assert _status(run, db_session, c_human, did) == (DomainLinkStatus.CONFIRMED, DecidedBy.HUMAN)
    assert _status(run, db_session, c_cand, did)[0] == DomainLinkStatus.CANDIDATE
    assert _company_state(run, db_session, c_rule) == CompanyDomainState.REVIEW_REQUIRED
    assert _company_state(run, db_session, c_human) == CompanyDomainState.CONFIRMED
    domain = run(domains_repo.get_domain_by_fqdn(db_session, "empresa.example"))
    assert (domain.is_shared, domain.shared_reason) == (True, SharedReason.MANUAL)
    # segunda chamada não faz nada, nem muda o motivo
    assert (
        run(domains_repo.mark_shared(db_session, did, SharedReason.LINK_ROOT_COUNT, now=_LATER))
        == []
    )
    domain = run(domains_repo.get_domain_by_fqdn(db_session, "empresa.example"))
    assert domain.shared_reason == SharedReason.MANUAL


def test_count_linked_roots(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    c1, did = _link_setup(run, db_session, make_company)
    c2 = make_company(name="Outra raiz").id
    c3 = make_company(name="Rejeitada").id
    assert run(domains_repo.count_linked_roots(db_session, did)) == 0
    run(links_repo.propose_link(db_session, _proposal(c1, did, DomainSource.SEARCH), now=TEST_NOW))
    assert run(domains_repo.count_linked_roots(db_session, did)) == 1
    run(links_repo.propose_link(db_session, _proposal(c2, did, DomainSource.SEARCH), now=TEST_NOW))
    assert run(domains_repo.count_linked_roots(db_session, did)) == 2
    _decide(run, db_session, _decision(c3, did, DomainLinkStatus.REJECTED, DecidedBy.RULE))
    assert run(domains_repo.count_linked_roots(db_session, did)) == 2


PEPPER = b"pepper-de-teste"
_EMAIL = "contato@empresa.example"
_PHONE = "+552130000000"


def _contact(**campos: Any) -> ContactUpsert:
    base: dict[str, Any] = {
        "type": ContactType.EMAIL,
        "normalized_value": _EMAIL,
        "origin": ContactOrigin.IMPORT,
    }
    return ContactUpsert(**{**base, **campos})


def _upsert(
    run: Callable[..., Any], s: AsyncSession, data: ContactUpsert, now: datetime = TEST_NOW
):
    return run(contacts_repo.upsert_contact(s, data, pepper=PEPPER, now=now))


def _contact_row(run: Callable[..., Any], s: AsyncSession, contact_id: uuid.UUID) -> ContactRow:
    row = run(
        s.execute(
            select(ContactRow)
            .where(ContactRow.id == contact_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return cast(ContactRow, row)


def test_upsert_contact_dono_inconsistente(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company().id
    domain = run(domains_repo.get_or_create_domain(db_session, "empresa.example")).id
    for data in (
        _contact(company_id=company, domain_id=domain),
        _contact(domain_id=domain),
        _contact(),
        _contact(origin=ContactOrigin.REGISTRY, domain_id=domain),
        _contact(origin=ContactOrigin.REGISTRY, company_id=company, domain_id=domain),
        _contact(origin=ContactOrigin.SITE, company_id=company),
        _contact(origin=ContactOrigin.SITE),
    ):
        with pytest.raises(ValueError, match="dono inconsistente") as info:
            _upsert(run, db_session, data)
        assert _EMAIL not in str(info.value)


def test_upsert_contact_registry_padroes(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company().id
    cid = _upsert(run, db_session, _contact(origin=ContactOrigin.REGISTRY, company_id=company))
    row = _contact_row(run, db_session, cid)
    assert (row.looks_personal, row.deobfuscated) == (False, False)
    assert (row.department, row.evidence_id, row.origin) == (
        Department.UNKNOWN,
        None,
        ContactOrigin.REGISTRY,
    )
    assert row.value_hash == value_hash(_EMAIL, PEPPER)
    assert (row.first_seen_at, row.last_seen_at) == (TEST_NOW, TEST_NOW)


def test_upsert_contact_classificacao_e_evidencia(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company().id
    first = _upsert(run, db_session, _contact(company_id=company))
    later = TEST_NOW + timedelta(days=1)
    better = _contact(
        company_id=company,
        department=Department.SALES,
        department_confidence=0.6,
        rule_id="r1",
        origin=ContactOrigin.REGISTRY,
    )
    assert _upsert(run, db_session, better, later) == first
    row = _contact_row(run, db_session, first)
    assert (row.department, float(row.department_confidence or 0), row.rule_id) == (
        Department.SALES,
        0.6,
        "r1",
    )
    assert (row.origin, row.first_seen_at, row.last_seen_at) == (
        ContactOrigin.IMPORT,
        TEST_NOW,
        later,
    )
    worse = _contact(
        company_id=company, department=Department.FINANCE, department_confidence=0.3, rule_id="r2"
    )
    _upsert(run, db_session, worse, later)
    row = _contact_row(run, db_session, first)
    assert (row.department, row.rule_id) == (Department.SALES, "r1")
    best = _contact(
        company_id=company, department=Department.FINANCE, department_confidence=0.9, rule_id="r3"
    )
    _upsert(run, db_session, best, later)
    row = _contact_row(run, db_session, first)
    assert (row.department, row.rule_id) == (Department.FINANCE, "r3")
    assert row.evidence_id is None
    assert (
        run(
            db_session.scalar(
                select(func.count()).select_from(ContactRow).where(ContactRow.company_id == company)
            )
        )
        == 1
    )


def test_upsert_contact_evidencia_so_se_nula(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    domain = run(domains_repo.get_or_create_domain(db_session, "empresa.example")).id

    def _ev(excerpt: str) -> uuid.UUID:
        return cast(
            uuid.UUID,
            run(
                evidence_repo.add_evidence(
                    db_session,
                    EvidenceCreate(
                        domain_id=domain,
                        company_id=None,
                        source_type=EvidenceSourceType.PAGE_TEXT,
                        kind=EvidenceKind.CONTACT_PUBLISHED,
                        source_url="https://empresa.example/",
                        excerpt=excerpt,
                        captured_at=TEST_NOW,
                    ),
                    now=TEST_NOW,
                )
            ),
        )

    e1, e2 = _ev("um"), _ev("dois")
    base = {"origin": ContactOrigin.SITE, "domain_id": domain}
    cid = _upsert(run, db_session, _contact(**base))
    _upsert(run, db_session, _contact(evidence_id=e1, **base))
    assert _contact_row(run, db_session, cid).evidence_id == e1
    _upsert(run, db_session, _contact(evidence_id=e2, **base))
    assert _contact_row(run, db_session, cid).evidence_id == e1


def test_upsert_contact_marcacoes_site(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    domain = run(domains_repo.get_or_create_domain(db_session, "empresa.example")).id
    base = {"origin": ContactOrigin.SITE, "domain_id": domain}
    cid = _upsert(run, db_session, _contact(looks_personal=True, deobfuscated=True, **base))
    _upsert(run, db_session, _contact(looks_personal=False, deobfuscated=False, **base))
    row = _contact_row(run, db_session, cid)
    assert (row.looks_personal, row.deobfuscated) == (True, False)


def test_upsert_contact_suprimido(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company().id
    for origin in (ContactOrigin.IMPORT, ContactOrigin.REGISTRY):
        run(
            db_session.execute(
                insert(SuppressionRow)
                .values(
                    type=ContactType.EMAIL,
                    value_hash=value_hash(_EMAIL, PEPPER),
                    reason=SuppressionReason.OPPOSITION,
                    created_at=TEST_NOW,
                )
                .on_conflict_do_nothing()
            )
        )
        assert _upsert(run, db_session, _contact(origin=origin, company_id=company)) is None
    count = run(
        db_session.scalar(
            select(func.count()).select_from(ContactRow).where(ContactRow.company_id == company)
        )
    )
    assert count == 0


def _check(**campos: Any) -> ContactCheckUpsert:
    base: dict[str, Any] = {
        "type": ContactType.EMAIL,
        "normalized_value": _EMAIL,
        "status": EmailCheckStatus.DELIVERABLE,
        "provider": "fake",
    }
    return ContactCheckUpsert(**{**base, **campos})


def _put_check(run: Callable[..., Any], s: AsyncSession, data: ContactCheckUpsert, now: datetime):
    return run(contacts_repo.upsert_contact_check(s, data, pepper=PEPPER, now=now))


def _get_check(run: Callable[..., Any], s: AsyncSession, value: str = _EMAIL) -> ContactCheckRow:
    row = run(contacts_repo.get_contact_check(s, ContactType.EMAIL, value_hash(value, PEPPER)))
    return cast(ContactCheckRow, row)


def test_contact_check_pago_nao_e_rebaixado(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    valid = TEST_NOW + timedelta(days=90)
    assert _put_check(run, db_session, _check(expires_at=valid), TEST_NOW) is True
    local = _check(provider="local", status=EmailCheckStatus.NOT_CHECKED)
    assert _put_check(run, db_session, local, TEST_NOW + timedelta(days=1)) is False
    assert _get_check(run, db_session).status == "DELIVERABLE"
    # sem validade (nulo = não expira) também protege
    other = _check(normalized_value="b@empresa.example")
    assert _put_check(run, db_session, other, TEST_NOW) is True
    other_local = _check(
        normalized_value="b@empresa.example", provider="local", status=EmailCheckStatus.UNKNOWN
    )
    assert _put_check(run, db_session, other_local, TEST_NOW) is False
    # pago sobrescreve pago
    assert _put_check(run, db_session, _check(status=EmailCheckStatus.CATCH_ALL), TEST_NOW) is True
    assert _get_check(run, db_session).status == "CATCH_ALL"


def test_contact_check_expirado_e_sobrescrito_por_local(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    expires = TEST_NOW + timedelta(days=1)
    _put_check(run, db_session, _check(expires_at=expires), TEST_NOW)
    local = _check(provider="local", status=EmailCheckStatus.NOT_CHECKED)
    assert _put_check(run, db_session, local, expires) is True
    row = _get_check(run, db_session)
    assert (row.provider, row.status, row.checked_at, row.expires_at) == (
        "local",
        "NOT_CHECKED",
        expires,
        None,
    )


def test_contact_check_status_invalido(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    with pytest.raises(ValueError, match="status incompatível"):
        _put_check(run, db_session, _check(status=PhoneCheckStatus.INVALID), TEST_NOW)
    with pytest.raises(ValueError, match="status incompatível"):
        _put_check(
            run,
            db_session,
            _check(
                type=ContactType.PHONE, normalized_value=_PHONE, status=EmailCheckStatus.UNKNOWN
            ),
            TEST_NOW,
        )
    with pytest.raises(ValueError, match="line_type"):
        _put_check(run, db_session, _check(line_type=PhoneLineType.MOBILE), TEST_NOW)
    ok = _check(
        type=ContactType.PHONE,
        normalized_value=_PHONE,
        status=PhoneCheckStatus.FORMAT_VALID,
        provider="local",
        line_type=PhoneLineType.FIXED,
    )
    assert _put_check(run, db_session, ok, TEST_NOW) is True


def test_get_contact_checks_omite_chave_sem_linha(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    _put_check(run, db_session, _check(), TEST_NOW)
    present = (ContactType.EMAIL, value_hash(_EMAIL, PEPPER))
    absent = (ContactType.PHONE, value_hash(_PHONE, PEPPER))
    found = run(contacts_repo.get_contact_checks(db_session, [present, absent]))
    assert list(found) == [present]
    assert found[present].status == "DELIVERABLE"
    assert run(contacts_repo.get_contact_checks(db_session, [])) == {}
    assert run(contacts_repo.get_contact_check(db_session, *absent)) is None


def test_list_contacts_for_validation(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company().id
    other = make_company(name="Outra").id
    confirmed = run(domains_repo.get_or_create_domain(db_session, "confirmado.example")).id
    candidate = run(domains_repo.get_or_create_domain(db_session, "candidato.example")).id
    for did, status in ((confirmed, DomainLinkStatus.CONFIRMED), (candidate, None)):
        run(
            links_repo.propose_link(
                db_session, _proposal(company, did, DomainSource.SEARCH), now=TEST_NOW
            )
        )
        if status is not None:
            _decide(run, db_session, _decision(company, did, status, DecidedBy.RULE))
    site = {"origin": ContactOrigin.SITE}
    _upsert(run, db_session, _contact(normalized_value="z@empresa.example", company_id=company))
    _upsert(
        run,
        db_session,
        _contact(
            origin=ContactOrigin.REGISTRY,
            type=ContactType.PHONE,
            normalized_value=_PHONE,
            company_id=company,
        ),
    )
    _upsert(
        run,
        db_session,
        _contact(normalized_value="a@confirmado.example", domain_id=confirmed, **site),
    )
    _upsert(
        run,
        db_session,
        _contact(normalized_value="a@candidato.example", domain_id=candidate, **site),
    )
    _upsert(run, db_session, _contact(normalized_value="o@empresa.example", company_id=other))
    rows = run(contacts_repo.list_contacts_for_validation(db_session, company))
    assert [(r.type, r.normalized_value) for r in rows] == [
        (ContactType.EMAIL, "a@confirmado.example"),
        (ContactType.EMAIL, "z@empresa.example"),
        (ContactType.PHONE, _PHONE),
    ]


def _suppress(
    run: Callable[..., Any],
    s: AsyncSession,
    value: str = _EMAIL,
    contact_type: ContactType = ContactType.EMAIL,
    reason: SuppressionReason = SuppressionReason.OPPOSITION,
    now: datetime = TEST_NOW,
) -> Any:
    return run(
        suppression_repo.add_suppression(
            s,
            contact_type=contact_type,
            normalized_value=value,
            reason=reason,
            pepper=PEPPER,
            now=now,
        )
    )


def _site_evidence(
    run: Callable[..., Any], s: AsyncSession, excerpt: str
) -> tuple[uuid.UUID, uuid.UUID]:
    did = run(domains_repo.get_or_create_domain(s, "empresa.example")).id
    ev = run(
        evidence_repo.add_evidence(s, _evidence_at(did, None, TEST_NOW, excerpt), now=TEST_NOW)
    )
    return did, ev


def _evidence_row(run: Callable[..., Any], s: AsyncSession, ev: uuid.UUID) -> EvidenceRow | None:
    return cast(
        "EvidenceRow | None",
        run(
            s.execute(
                select(EvidenceRow)
                .where(EvidenceRow.id == ev)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none(),
    )


def test_add_suppression_apaga_contato_e_evidencia_exclusiva(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    did, ev = _site_evidence(run, db_session, f"fale com {_EMAIL}")
    _upsert(run, db_session, _contact(origin=ContactOrigin.SITE, domain_id=did, evidence_id=ev))
    out = _suppress(run, db_session)
    assert (out.created, out.contacts_deleted, out.evidence_deleted, out.evidence_redacted) == (
        True,
        1,
        1,
        0,
    )
    assert _evidence_row(run, db_session, ev) is None


def test_add_suppression_redige_evidencia_usada_por_outro_contato(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    did, ev = _site_evidence(
        run, db_session, "fale com CONTATO@Empresa.example ou vendas@x.example"
    )
    site = {"origin": ContactOrigin.SITE, "domain_id": did, "evidence_id": ev}
    _upsert(run, db_session, _contact(**site))
    _upsert(run, db_session, _contact(normalized_value="vendas@x.example", **site))
    before = _evidence_row(run, db_session, ev)
    assert before is not None
    old_hash = before.content_hash
    out = _suppress(run, db_session)
    assert (out.contacts_deleted, out.evidence_deleted, out.evidence_redacted) == (1, 0, 1)
    row = _evidence_row(run, db_session, ev)
    assert row is not None
    assert row.excerpt == "[suprimido]"  # trecho inteiro, nunca parcial
    expected = hashlib.sha256(
        f"{row.kind.value}\x1f{row.source_url}\x1f{row.excerpt}".encode()
    ).hexdigest()
    assert row.content_hash == expected != old_hash


def test_add_suppression_redige_evidencia_usada_por_vinculo(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company().id
    did, ev = _site_evidence(run, db_session, f"email {_EMAIL}")
    _upsert(run, db_session, _contact(origin=ContactOrigin.SITE, domain_id=did, evidence_id=ev))
    link = run(
        links_repo.propose_link(
            db_session,
            LinkProposal(
                company_id=company,
                domain_id=did,
                kind=DomainLinkKind.WEBSITE,
                source=DomainSource.INFORMED,
            ),
            now=TEST_NOW,
        )
    )
    run(links_repo.attach_evidence(db_session, link, [ev]))
    out = _suppress(run, db_session)
    assert (out.evidence_deleted, out.evidence_redacted) == (0, 1)
    row = _evidence_row(run, db_session, ev)
    assert row is not None
    assert row.excerpt == "[suprimido]"


def test_add_suppression_redige_telefone_com_mascara(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company().id
    phone = "+5521999998888"
    did, ev = _site_evidence(
        run, db_session, "ligue (21) 99999-8888, +55 21 99999-8888 ou 21 3000-0000"
    )
    site = {"origin": ContactOrigin.SITE, "domain_id": did, "evidence_id": ev}
    _upsert(
        run,
        db_session,
        _contact(type=ContactType.PHONE, normalized_value=phone, **site),
    )
    _upsert(run, db_session, _contact(normalized_value="vendas@x.example", **site))
    out = _suppress(run, db_session, phone, ContactType.PHONE)
    assert (out.contacts_deleted, out.evidence_redacted) == (1, 1)
    row = _evidence_row(run, db_session, ev)
    assert row is not None
    assert row.excerpt == "[suprimido]"
    assert company


def test_add_suppression_apaga_verificacao(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    now = TEST_NOW
    _put_check(run, db_session, _check(), now)
    out = _suppress(run, db_session)
    assert out.checks_deleted == 1
    count = run(db_session.scalar(select(func.count()).select_from(ContactCheckRow)))
    assert count == 0


def test_add_suppression_apaga_contato_do_cadastro(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    company = make_company().id
    _upsert(run, db_session, _contact(origin=ContactOrigin.REGISTRY, company_id=company))
    out = _suppress(run, db_session)
    assert out.contacts_deleted == 1


def test_add_suppression_segunda_chamada_mantem_original(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    _suppress(run, db_session, reason=SuppressionReason.OPPOSITION)
    later = TEST_NOW + timedelta(days=1)
    out = _suppress(run, db_session, reason=SuppressionReason.BLOCK, now=later)
    assert out.created is False
    row = run(db_session.execute(select(SuppressionRow))).scalar_one()
    assert (row.reason, row.created_at) == (SuppressionReason.OPPOSITION, TEST_NOW)


def test_suppressed_hashes_devolve_so_os_presentes(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    _suppress(run, db_session)
    present = value_hash(_EMAIL, PEPPER)
    absent = value_hash("outro@empresa.example", PEPPER)
    assert run(
        suppression_repo.suppressed_hashes(db_session, ContactType.EMAIL, [present, absent])
    ) == {present}
    assert (
        run(suppression_repo.suppressed_hashes(db_session, ContactType.PHONE, [present])) == set()
    )
    assert run(suppression_repo.suppressed_hashes(db_session, ContactType.EMAIL, [])) == set()


def _job(
    run: Callable[..., Any], s: AsyncSession, *, key: str | None = None, **campos: Any
) -> uuid.UUID:
    import_id, _ = _create(run, s)
    data = JobCreate(
        import_id=import_id,
        options=JobOptions(),
        budget_usd=Decimal("10"),
        idempotency_key=key,
        **campos,
    )
    job_id, created = run(jobs_repo.create_job(s, data, now=TEST_NOW))
    assert created is True
    return cast(uuid.UUID, job_id)


def _get_job(run: Callable[..., Any], s: AsyncSession, job_id: uuid.UUID) -> JobRow:
    run(s.flush())
    s.expire_all()
    row = run(jobs_repo.get_job(s, job_id))
    assert row is not None
    return cast(JobRow, row)


def test_create_job_idempotente(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id = _job(run, db_session, key="k1")
    row = _get_job(run, db_session, job_id)
    assert row.status == JobStatus.QUEUED
    assert row.created_at == TEST_NOW
    data = JobCreate(
        import_id=row.import_id, options=JobOptions(), budget_usd=Decimal("1"), idempotency_key="k1"
    )
    assert run(jobs_repo.create_job(db_session, data, now=TEST_NOW)) == (job_id, False)
    # sem chave: sempre cria
    sem_chave = JobCreate(import_id=row.import_id, options=JobOptions(), budget_usd=Decimal("1"))
    a, created_a = run(jobs_repo.create_job(db_session, sem_chave, now=TEST_NOW))
    b, created_b = run(jobs_repo.create_job(db_session, sem_chave, now=TEST_NOW))
    assert (created_a, created_b, a != b) == (True, True, True)


def test_set_job_status_expected_e_datas(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id = _job(run, db_session)
    later = TEST_NOW + timedelta(minutes=5)
    assert run(
        jobs_repo.set_job_status(
            db_session, job_id, JobStatus.RUNNING, now=TEST_NOW, expected={JobStatus.QUEUED}
        )
    )
    assert _get_job(run, db_session, job_id).started_at == TEST_NOW
    assert not run(
        jobs_repo.set_job_status(
            db_session, job_id, JobStatus.RUNNING, now=later, expected={JobStatus.QUEUED}
        )
    )
    # volta à fila e a RUNNING de novo: started_at é o da primeira ida
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.PAUSED_BUDGET, now=later))
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.RUNNING, now=later))
    row = _get_job(run, db_session, job_id)
    assert (row.started_at, row.finished_at) == (TEST_NOW, None)
    assert run(jobs_repo.set_job_status(db_session, job_id, JobStatus.CANCELLED, now=later))
    row = _get_job(run, db_session, job_id)
    assert (row.status, row.finished_at) == (JobStatus.CANCELLED, later)
    assert not run(
        jobs_repo.set_job_status(
            db_session, uuid.uuid4(), JobStatus.RUNNING, now=later, expected={JobStatus.QUEUED}
        )
    )


def test_mark_job_finished_so_em_paused_budget_uma_vez(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _job(run, db_session)
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.RUNNING, now=TEST_NOW))
    assert not run(jobs_repo.mark_job_finished(db_session, job_id, now=TEST_NOW))
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.PAUSED_BUDGET, now=TEST_NOW))
    later = TEST_NOW + timedelta(hours=1)
    assert run(jobs_repo.mark_job_finished(db_session, job_id, now=later))
    assert not run(jobs_repo.mark_job_finished(db_session, job_id, now=later + timedelta(hours=1)))
    row = _get_job(run, db_session, job_id)
    assert (row.status, row.finished_at) == (JobStatus.PAUSED_BUDGET, later)


def test_increment_counters(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id = _job(run, db_session)
    run(jobs_repo.increment_counters(db_session, job_id, {}))
    assert _get_job(run, db_session, job_id).counters == {}
    run(jobs_repo.increment_counters(db_session, job_id, {"registry.contacts_email": 2}))
    run(
        jobs_repo.increment_counters(
            db_session, job_id, {"registry.contacts_email": 3, "registry.contacts_phone": 1}
        )
    )
    counters = _get_job(run, db_session, job_id).counters
    assert counters == {"registry.contacts_email": 5, "registry.contacts_phone": 1}
    with pytest.raises(ValueError, match="unknown counter key"):
        run(jobs_repo.increment_counters(db_session, job_id, {"registry_active": 1}))
    with pytest.raises(ValueError, match="invalid counter value"):
        run(jobs_repo.increment_counters(db_session, job_id, {"registry.contacts_email": -1}))
    assert _get_job(run, db_session, job_id).counters == counters


def test_list_jobs_by_status_ordenado(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    import_id, _ = _create(run, db_session)
    ids = []
    for minutes in (2, 0, 1):
        data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("1"))
        job_id, _ = run(
            jobs_repo.create_job(db_session, data, now=TEST_NOW + timedelta(minutes=minutes))
        )
        ids.append(job_id)
    run(jobs_repo.set_job_status(db_session, ids[0], JobStatus.RUNNING, now=TEST_NOW))
    queued = run(jobs_repo.list_jobs_by_status(db_session, {JobStatus.QUEUED}))
    assert [r.id for r in queued] == [ids[1], ids[2]]
    both = run(jobs_repo.list_jobs_by_status(db_session, [JobStatus.QUEUED, JobStatus.RUNNING]))
    assert [r.id for r in both] == [ids[1], ids[2], ids[0]]
    assert run(jobs_repo.list_jobs_by_status(db_session, [])) == []


def test_set_seed_progress(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id = _job(run, db_session)
    run(
        jobs_repo.set_seed_progress(
            db_session, job_id, cursor="12345678000195", done=False, now=TEST_NOW
        )
    )
    row = _get_job(run, db_session, job_id)
    assert (row.seed_cursor, row.seeded_at) == ("12345678000195", None)
    later = TEST_NOW + timedelta(minutes=1)
    run(
        jobs_repo.set_seed_progress(
            db_session, job_id, cursor="99999999000100", done=True, now=later
        )
    )
    row = _get_job(run, db_session, job_id)
    assert (row.seed_cursor, row.seeded_at) == ("99999999000100", later)


def _running_job(run: Callable[..., Any], s: AsyncSession, budget: str = "1") -> uuid.UUID:
    job_id = _job(run, s)
    run(s.execute(update(JobRow).where(JobRow.id == job_id).values(budget_usd=Decimal(budget))))
    run(jobs_repo.set_job_status(s, job_id, JobStatus.RUNNING, now=TEST_NOW))
    return job_id


def _money(run: Callable[..., Any], s: AsyncSession, job_id: uuid.UUID) -> tuple[Decimal, Decimal]:
    row = run(s.execute(select(JobRow.reserved_usd, JobRow.spent_usd).where(JobRow.id == job_id)))
    reserved, spent = row.one()
    return reserved, spent


@pytest.mark.parametrize("amount", [Decimal("-1"), Decimal("NaN"), Decimal("Infinity")])
def test_reserve_budget_recusa_valor_invalido(
    db_session: AsyncSession, run: Callable[..., Any], amount: Decimal
) -> None:
    job_id = _running_job(run, db_session)
    with pytest.raises(ValueError, match=r"deve ser|fora de"):
        run(jobs_repo.reserve_budget(db_session, job_id, amount))
    assert _money(run, db_session, job_id) == (Decimal(0), Decimal(0))


def test_reserve_budget_zero_aceita_sem_tocar_no_banco(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _job(run, db_session)  # QUEUED: com valor > 0 seria recusado
    assert run(jobs_repo.reserve_budget(db_session, job_id, Decimal(0))) is True
    assert run(jobs_repo.reserve_budget(db_session, uuid.uuid4(), Decimal(0))) is True


def test_reserve_budget_respeita_o_limite_exato(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _running_job(run, db_session, "0.010000")
    assert run(jobs_repo.reserve_budget(db_session, job_id, Decimal("0.010000"))) is True
    assert run(jobs_repo.reserve_budget(db_session, job_id, Decimal("0.000001"))) is False
    assert _money(run, db_session, job_id)[0] == Decimal("0.010000")


@pytest.mark.parametrize(
    ("reserved", "actual"),
    [
        (Decimal("-1"), Decimal(0)),
        (Decimal(0), Decimal("-1")),
        (Decimal("NaN"), Decimal(0)),
        (Decimal(0), Decimal("NaN")),
    ],
)
def test_settle_budget_recusa_valor_invalido(
    db_session: AsyncSession, run: Callable[..., Any], reserved: Decimal, actual: Decimal
) -> None:
    job_id = _running_job(run, db_session)
    with pytest.raises(ValueError, match=r"deve ser|fora de"):
        run(jobs_repo.settle_budget(db_session, job_id, reserved=reserved, actual=actual))


def test_release_budget_recusa_valor_invalido(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _running_job(run, db_session)
    for amount in (Decimal("-1"), Decimal("NaN")):
        with pytest.raises(ValueError, match=r"deve ser|fora de"):
            run(jobs_repo.release_budget(db_session, job_id, amount))


def test_release_budget_devolve_sem_gastar(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _running_job(run, db_session)
    assert run(jobs_repo.reserve_budget(db_session, job_id, Decimal("0.5"))) is True
    run(jobs_repo.release_budget(db_session, job_id, Decimal("0.5")))
    assert _money(run, db_session, job_id) == (Decimal(0), Decimal(0))


def test_settle_budget_nao_deixa_reservado_negativo_e_vale_em_job_cancelado(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _running_job(run, db_session)
    assert run(jobs_repo.reserve_budget(db_session, job_id, Decimal("0.2"))) is True
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.CANCELLED, now=TEST_NOW))
    run(jobs_repo.settle_budget(db_session, job_id, reserved=Decimal("0.5"), actual=Decimal("0.3")))
    assert _money(run, db_session, job_id) == (Decimal(0), Decimal("0.3"))


def _usage(job_id: uuid.UUID | None, **over: Any) -> ProviderUsageCreate:
    fields: dict[str, Any] = {
        "job_id": job_id,
        "provider": "fake",
        "operation": "search",
        "units": 1,
        "estimated_cost_usd": Decimal("0.005"),
    }
    fields.update(over)
    return ProviderUsageCreate(**fields)


def _usage_row(run: Callable[..., Any], s: AsyncSession, usage_id: uuid.UUID) -> ProviderUsageRow:
    run(s.flush())
    row = run(
        s.execute(
            select(ProviderUsageRow)
            .where(ProviderUsageRow.id == usage_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return cast(ProviderUsageRow, row)


@pytest.mark.parametrize(
    "over",
    [
        {"operation": "verify_email"},
        {"units": -1},
        {"estimated_cost_usd": Decimal("-0.1")},
        {"estimated_cost_usd": Decimal("NaN")},
    ],
)
def test_record_usage_recusa_entrada_invalida(
    db_session: AsyncSession, run: Callable[..., Any], over: dict[str, Any]
) -> None:
    with pytest.raises(ValueError, match=r"deve ser|fora de"):
        run(usage_repo.record_usage(db_session, _usage(None, **over), now=TEST_NOW))


def test_record_e_settle_usage(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    usage_id = run(usage_repo.record_usage(db_session, _usage(None), now=TEST_NOW))
    row = _usage_row(run, db_session, usage_id)
    assert row.actual_cost_usd is None
    assert row.metadata_minimized == {}
    assert row.created_at == TEST_NOW
    run(
        usage_repo.settle_usage(
            db_session,
            usage_id,
            units=3,
            actual_cost_usd=Decimal("0.015"),
            metadata_minimized={"model": "m", "input_tokens": 7},
        )
    )
    row = _usage_row(run, db_session, usage_id)
    assert (row.units, row.actual_cost_usd) == (3, Decimal("0.015"))
    assert row.metadata_minimized == {"model": "m", "input_tokens": 7}
    for kwargs in (
        {"units": -1, "actual_cost_usd": Decimal(0)},
        {"units": 1, "actual_cost_usd": Decimal("NaN")},
        {"units": 1, "actual_cost_usd": Decimal("-1")},
    ):
        with pytest.raises(ValueError, match=r"deve ser|fora de"):
            run(usage_repo.settle_usage(db_session, usage_id, metadata_minimized={}, **kwargs))


def test_settle_orphan_reservations(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id = _running_job(run, db_session)
    assert run(jobs_repo.reserve_budget(db_session, job_id, Decimal("0.2"))) is True
    orphan = run(
        usage_repo.record_usage(
            db_session, _usage(job_id, estimated_cost_usd=Decimal("0.2")), now=TEST_NOW
        )
    )
    cli = run(usage_repo.record_usage(db_session, _usage(None), now=TEST_NOW))
    done = run(usage_repo.record_usage(db_session, _usage(job_id), now=TEST_NOW))
    run(
        usage_repo.settle_usage(
            db_session, done, units=1, actual_cost_usd=Decimal("0.1"), metadata_minimized={}
        )
    )
    result = run(jobs_repo.settle_orphan_reservations(db_session, now=TEST_NOW))
    assert result == [(job_id, Decimal("0.2"))]
    assert _money(run, db_session, job_id) == (Decimal(0), Decimal("0.2"))
    assert _usage_row(run, db_session, orphan).metadata_minimized == {"outcome": "orphan"}
    assert _usage_row(run, db_session, orphan).actual_cost_usd == Decimal("0.2")
    assert _usage_row(run, db_session, cli).actual_cost_usd is None
    assert _usage_row(run, db_session, done).metadata_minimized == {}
    assert run(jobs_repo.settle_orphan_reservations(db_session, now=TEST_NOW)) == []


def test_reserva_concorrente_nao_passa_do_limite(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    async def _setup() -> uuid.UUID:
        async with committed_session_factory() as s:
            import_id, _ = await imports_repo.create_import(
                s, kind=ImportKind.COMPANIES, filename="a.csv", sha256=SHA, now=TEST_NOW
            )
            data = JobCreate(
                import_id=import_id, options=JobOptions(), budget_usd=Decimal("0.010000")
            )
            job_id, _ = await jobs_repo.create_job(s, data, now=TEST_NOW)
            await jobs_repo.set_job_status(s, job_id, JobStatus.RUNNING, now=TEST_NOW)
            await s.commit()
            return cast(uuid.UUID, job_id)

    job_id = run(_setup())
    barrier = asyncio.Barrier(2)

    async def _reserve() -> bool:
        async with committed_session_factory() as s:
            await barrier.wait()
            ok = await jobs_repo.reserve_budget(s, job_id, Decimal("0.006000"))
            await s.commit()
            return ok

    results = run(_gather(_reserve(), _reserve()))
    assert sorted(results) == [False, True]

    async def _read() -> Decimal:
        async with committed_session_factory() as s:
            return cast(
                Decimal, await s.scalar(select(JobRow.reserved_usd).where(JobRow.id == job_id))
            )

    assert run(_read()) == Decimal("0.006000")


async def _gather(*aws: Any) -> list[Any]:
    return list(await asyncio.gather(*aws))


# ---------- fila de itens (R19) ----------


def _companies(
    run: Callable[..., Any], s: AsyncSession, n: int, import_id: uuid.UUID, seed: int = 7
) -> list[uuid.UUID]:
    factory = CnpjFactory(seed)
    ids = []
    for _ in range(n):
        company_id, _ = run(
            companies_repo.upsert_company(
                s, CompanyUpsert(cnpj=factory.numeric(), import_id=import_id), now=TEST_NOW
            )
        )
        ids.append(company_id)
    return ids


def _queue(
    run: Callable[..., Any], s: AsyncSession, n: int = 1, status: JobStatus = JobStatus.RUNNING
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    job_id = _job(run, s)
    import_id = _get_job(run, s, job_id).import_id
    run(jobs_repo.set_job_status(s, job_id, status, now=TEST_NOW))
    return job_id, _companies(run, s, n, import_id)


def _item(
    run: Callable[..., Any], s: AsyncSession, job_id: uuid.UUID, company_id: uuid.UUID, step: Step
) -> JobItemRow:
    run(s.flush())
    s.expire_all()
    row = run(
        s.scalar(
            select(JobItemRow).where(
                JobItemRow.job_id == job_id,
                JobItemRow.company_id == company_id,
                JobItemRow.step == step,
            )
        )
    )
    assert row is not None
    return cast(JobItemRow, row)


def test_enqueue_items_idempotente_e_com_prioridade(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, companies = _queue(run, db_session, 2)
    assert (
        run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
        == 2
    )
    assert (
        run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
        == 0
    )
    assert run(items_repo.enqueue_items(db_session, job_id, [], Step.REGISTRY, now=TEST_NOW)) == 0
    row = _item(run, db_session, job_id, companies[0], Step.REGISTRY)
    assert row.status == JobItemStatus.PENDING
    assert row.priority == STEP_PRIORITY[Step.REGISTRY]
    assert row.attempt_count == 0
    assert row.created_at == TEST_NOW


def test_claim_items_ordena_por_prioridade_e_seq(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, companies = _queue(run, db_session, 3)
    run(
        items_repo.enqueue_items(
            db_session, job_id, [companies[2], companies[0]], Step.REGISTRY, now=TEST_NOW
        )
    )
    run(
        items_repo.enqueue_items(
            db_session, job_id, [companies[1]], Step.VALIDATE_FREE, now=TEST_NOW
        )
    )
    claimed = run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10))
    assert [(c.company_id, c.step) for c in claimed] == [
        (companies[1], Step.VALIDATE_FREE),
        (companies[2], Step.REGISTRY),
        (companies[0], Step.REGISTRY),
    ]
    first = claimed[0]
    assert first.attempt == 1
    assert first.locked_until == TEST_NOW + timedelta(seconds=JOB_ITEM_LEASE_SECONDS)
    assert first.options == JobOptions()
    assert first.job_id == job_id
    row = _item(run, db_session, job_id, companies[1], Step.VALIDATE_FREE)
    assert row.status == JobItemStatus.RUNNING
    assert row.locked_until == first.locked_until
    assert row.attempt_count == 1
    assert run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10)) == []


def test_claim_items_respeita_limit(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id, companies = _queue(run, db_session, 3)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    claimed = run(items_repo.claim_items(db_session, now=TEST_NOW, limit=2))
    assert [c.company_id for c in claimed] == companies[:2]


@pytest.mark.parametrize("status", [JobStatus.QUEUED, JobStatus.CANCELLED, JobStatus.COMPLETED])
def test_claim_items_ignora_job_fora_de_running_e_paused(
    db_session: AsyncSession, run: Callable[..., Any], status: JobStatus
) -> None:
    job_id, companies = _queue(run, db_session, 1)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    run(jobs_repo.set_job_status(db_session, job_id, status, now=TEST_NOW))
    assert run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10)) == []


def test_claim_items_filtra_por_job(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_a, companies_a = _queue(run, db_session, 1)
    job_b, companies_b = _queue(run, db_session, 1)
    run(items_repo.enqueue_items(db_session, job_a, companies_a, Step.REGISTRY, now=TEST_NOW))
    run(items_repo.enqueue_items(db_session, job_b, companies_b, Step.REGISTRY, now=TEST_NOW))
    claimed = run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10, job_id=job_b))
    assert [c.job_id for c in claimed] == [job_b]


def test_claim_items_etapa_paga(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id, companies = _queue(run, db_session, 1)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.DOMAIN_PAID, now=TEST_NOW))
    assert run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10, allow_paid=False)) == []
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.PAUSED_BUDGET, now=TEST_NOW))
    assert run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10)) == []
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.RUNNING, now=TEST_NOW))
    assert len(run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10))) == 1


def test_claim_items_etapa_gratuita_em_job_pausado(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, companies = _queue(run, db_session, 1, JobStatus.PAUSED_BUDGET)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    assert len(run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10))) == 1


def test_claim_items_retry_futuro_nao_sai(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, companies = _queue(run, db_session, 1)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    retry_at = TEST_NOW + timedelta(seconds=60)
    run(db_session.execute(update(JobItemRow).values(next_retry_at=retry_at)))
    assert run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10)) == []
    assert len(run(items_repo.claim_items(db_session, now=retry_at, limit=10))) == 1


def test_claim_items_posse_vencida_volta_com_attempt_2_ate_o_limite(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, companies = _queue(run, db_session, 1)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    lease = timedelta(seconds=10)
    now = TEST_NOW
    attempts = []
    for _ in range(4):
        claimed = run(items_repo.claim_items(db_session, now=now, limit=1, lease_seconds=10))
        attempts.extend(c.attempt for c in claimed)
        assert run(items_repo.claim_items(db_session, now=now, limit=1)) == []  # dentro da posse
        now += lease + timedelta(seconds=1)
    assert attempts == [1, 2, 3]  # a 4a reserva é recusada: tentativas esgotadas


def test_extend_lease_devolve_token_novo_e_o_antigo_morre(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, companies = _queue(run, db_session, 1)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    (old,) = run(items_repo.claim_items(db_session, now=TEST_NOW, limit=1))
    later = TEST_NOW + timedelta(seconds=100)
    new = run(items_repo.extend_lease(db_session, old, now=later, lease_seconds=500))
    assert new is not None
    assert new.locked_until == later + timedelta(seconds=500)
    assert (new.id, new.attempt, new.options) == (old.id, old.attempt, old.options)
    assert run(items_repo.extend_lease(db_session, old, now=later)) is None
    assert run(items_repo.extend_lease(db_session, new, now=later)) is not None


def test_fail_exhausted_leases(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id, companies = _queue(run, db_session, 2)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    now = TEST_NOW
    for _ in range(3):
        run(items_repo.claim_items(db_session, now=now, limit=1, lease_seconds=10))
        now += timedelta(seconds=11)
    # item 0 esgotado e vencido; item 1 ainda PENDING
    assert run(items_repo.fail_exhausted_leases(db_session, now=TEST_NOW)) == []
    failed = run(items_repo.fail_exhausted_leases(db_session, now=now))
    assert [(f.company_id, f.attempt) for f in failed] == [(companies[0], 3)]
    assert failed[0].locked_until == now - timedelta(seconds=11) + timedelta(seconds=10)
    row = _item(run, db_session, job_id, companies[0], Step.REGISTRY)
    assert (row.status, row.error_code, row.locked_until) == (
        JobItemStatus.FAILED,
        "WORKER_MAX_ATTEMPTS_EXCEEDED",
        None,
    )
    assert (
        _item(run, db_session, job_id, companies[1], Step.REGISTRY).status == JobItemStatus.PENDING
    )
    assert run(items_repo.fail_exhausted_leases(db_session, now=now)) == []


def _claim_one(
    run: Callable[..., Any],
    s: AsyncSession,
    step: Step = Step.REGISTRY,
    status: JobStatus = JobStatus.RUNNING,
) -> tuple[uuid.UUID, uuid.UUID, Any]:
    job_id, companies = _queue(run, s, 1, status)
    run(items_repo.enqueue_items(s, job_id, companies, step, now=TEST_NOW))
    (item,) = run(items_repo.claim_items(s, now=TEST_NOW, limit=1))
    return job_id, companies[0], item


def _counters(run: Callable[..., Any], s: AsyncSession, job_id: uuid.UUID) -> dict[str, int]:
    return dict(_get_job(run, s, job_id).counters)


def test_complete_item_recusa_status_invalido(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, item = _claim_one(run, db_session)
    for bad in (JobItemStatus.FAILED, JobItemStatus.PENDING, JobItemStatus.CANCELLED):
        with pytest.raises(ValueError, match="DONE ou SKIPPED"):
            run(items_repo.complete_item(db_session, item, status=bad, now=TEST_NOW))
    assert _item(run, db_session, job_id, company_id, Step.REGISTRY).status == (
        JobItemStatus.RUNNING
    )


def test_complete_item_em_item_que_nao_esta_running_devolve_false(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, companies = _queue(run, db_session, 1)
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    (item,) = run(items_repo.claim_items(db_session, now=TEST_NOW, limit=1))
    assert run(
        items_repo.complete_item(
            db_session,
            item,
            status=JobItemStatus.DONE,
            now=TEST_NOW,
            counters={"registry.active": 1},
        )
    )
    again = run(
        items_repo.complete_item(
            db_session,
            item,
            status=JobItemStatus.DONE,
            now=TEST_NOW,
            next_step=Step.DOMAIN_FREE,
            counters={"registry.active": 1},
        )
    )
    assert again is False
    assert _counters(run, db_session, job_id) == {"registry.active": 1}
    assert run(items_repo.count_pending(db_session, job_id, Step.DOMAIN_FREE)) == 0


def test_complete_item_grava_done_e_limpa_posse(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, item = _claim_one(run, db_session)
    assert run(
        items_repo.complete_item(
            db_session, item, status=JobItemStatus.SKIPPED, now=TEST_NOW, next_step=Step.DOMAIN_FREE
        )
    )
    row = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert (row.status, row.locked_until, row.error_code) == (JobItemStatus.SKIPPED, None, None)
    nxt = _item(run, db_session, job_id, company_id, Step.DOMAIN_FREE)
    assert nxt.status == JobItemStatus.PENDING


def test_fail_item_recusa_codigo_fora_do_padrao(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, item = _claim_one(run, db_session)
    for bad in ("minusculo", "", "1ABC", "A" * 65):
        with pytest.raises(ValueError, match="error_code"):
            run(items_repo.fail_item(db_session, item, error_code=bad, now=TEST_NOW))
    assert _item(run, db_session, job_id, company_id, Step.REGISTRY).status == (
        JobItemStatus.RUNNING
    )


def test_fail_item_grava_failed_codigo_e_contadores(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, item = _claim_one(run, db_session)
    assert run(
        items_repo.fail_item(
            db_session, item, error_code="DOMAIN_X", now=TEST_NOW, counters={"registry.active": 2}
        )
    )
    row = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert (row.status, row.error_code, row.locked_until) == (
        JobItemStatus.FAILED,
        "DOMAIN_X",
        None,
    )
    assert _counters(run, db_session, job_id) == {"registry.active": 2}


def test_mark_waiting_budget_grava_estado_terminal(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, item = _claim_one(run, db_session, Step.DOMAIN_PAID)
    assert run(
        items_repo.mark_waiting_budget(
            db_session, item, now=TEST_NOW, counters={"registry.active": 1}
        )
    )
    row = _item(run, db_session, job_id, company_id, Step.DOMAIN_PAID)
    assert (row.status, row.error_code, row.locked_until) == (
        JobItemStatus.WAITING_BUDGET,
        "BUDGET_EXCEEDED",
        None,
    )
    assert row.attempt_count == 1
    assert _counters(run, db_session, job_id) == {"registry.active": 1}


def test_posse_perdida_nao_grava_nada(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id, company_id, item = _claim_one(run, db_session)
    stale = replace(item, locked_until=item.locked_until - timedelta(seconds=1))
    counters = {"registry.active": 1}
    assert not run(
        items_repo.complete_item(
            db_session,
            stale,
            status=JobItemStatus.DONE,
            now=TEST_NOW,
            next_step=Step.DOMAIN_FREE,
            counters=counters,
        )
    )
    assert not run(
        items_repo.fail_item(
            db_session, stale, error_code="DOMAIN_X", now=TEST_NOW, counters=counters
        )
    )
    assert not run(
        items_repo.mark_waiting_budget(db_session, stale, now=TEST_NOW, counters=counters)
    )
    row = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert (row.status, row.locked_until) == (JobItemStatus.RUNNING, item.locked_until)
    assert _counters(run, db_session, job_id) == {}
    assert run(items_repo.count_pending(db_session, job_id, Step.DOMAIN_FREE)) == 0


def test_complete_item_em_job_pausado_estaciona_etapa_paga_e_cancelado_nao_cria(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, item = _claim_one(run, db_session, Step.DOMAIN_FREE)
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.PAUSED_BUDGET, now=TEST_NOW))
    assert run(
        items_repo.complete_item(
            db_session, item, status=JobItemStatus.DONE, now=TEST_NOW, next_step=Step.DOMAIN_PAID
        )
    )
    paid = _item(run, db_session, job_id, company_id, Step.DOMAIN_PAID)
    assert paid.status == JobItemStatus.WAITING_BUDGET
    job2, company2, item2 = _claim_one(run, db_session)
    run(jobs_repo.set_job_status(db_session, job2, JobStatus.CANCELLED, now=TEST_NOW))
    assert run(
        items_repo.complete_item(
            db_session, item2, status=JobItemStatus.DONE, now=TEST_NOW, next_step=Step.DOMAIN_FREE
        )
    )
    assert run(items_repo.count_pending(db_session, job2, Step.DOMAIN_FREE)) == 0
    assert _item(run, db_session, job2, company2, Step.REGISTRY).status == JobItemStatus.DONE


def test_contagens_da_fila(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id, companies = _queue(run, db_session, 2)
    assert run(items_repo.count_items_by_status(db_session, job_id)) == {}
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    run(items_repo.enqueue_items(db_session, job_id, companies[:1], Step.DOMAIN_FREE, now=TEST_NOW))
    run(items_repo.claim_items(db_session, now=TEST_NOW, limit=1))  # DOMAIN_FREE, prioridade maior
    assert run(items_repo.count_items_by_status(db_session, job_id)) == {
        JobItemStatus.PENDING: 2,
        JobItemStatus.RUNNING: 1,
    }
    assert run(items_repo.count_items_by_step_status(db_session, job_id)) == {
        (Step.REGISTRY, JobItemStatus.PENDING): 2,
        (Step.DOMAIN_FREE, JobItemStatus.RUNNING): 1,
    }
    assert run(items_repo.count_pending(db_session, job_id, Step.REGISTRY)) == 2
    assert run(items_repo.count_pending(db_session, job_id, Step.DOMAIN_FREE)) == 0


def test_claim_concorrente_nunca_entrega_o_mesmo_item(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    async def _setup() -> uuid.UUID:
        async with committed_session_factory() as s:
            import_id, _ = await imports_repo.create_import(
                s, kind=ImportKind.COMPANIES, filename="a.csv", sha256=SHA, now=TEST_NOW
            )
            data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("1"))
            job_id, _ = await jobs_repo.create_job(s, data, now=TEST_NOW)
            await jobs_repo.set_job_status(s, job_id, JobStatus.RUNNING, now=TEST_NOW)
            factory = CnpjFactory(11)
            ids = []
            for _ in range(10):
                company_id, _ = await companies_repo.upsert_company(
                    s, CompanyUpsert(cnpj=factory.numeric(), import_id=import_id), now=TEST_NOW
                )
                ids.append(company_id)
            await items_repo.enqueue_items(s, job_id, ids, Step.REGISTRY, now=TEST_NOW)
            await s.commit()
            return cast(uuid.UUID, job_id)

    job_id = run(_setup())
    barrier = asyncio.Barrier(3)

    async def _worker() -> list[uuid.UUID]:
        async with committed_session_factory() as s:
            await barrier.wait()
            claimed = await items_repo.claim_items(s, now=TEST_NOW, limit=6, job_id=job_id)
            await asyncio.sleep(0.1)  # as travas seguem presas; os outros precisam pular
            await s.commit()
            return [c.id for c in claimed]

    async def _three() -> list[list[uuid.UUID]]:
        return list(await asyncio.gather(_worker(), _worker(), _worker()))

    batches = run(_three())
    all_ids = [i for batch in batches for i in batch]
    assert len(all_ids) == len(set(all_ids)) == 10
    assert sorted(len(b) for b in batches) == [0, 4, 6]


# ---------- fila III: devolução, estacionamento, cancelamento, varreduras (R30, R33) ----------

_EXPIRED = TEST_NOW + timedelta(seconds=JOB_ITEM_LEASE_SECONDS + 1)
_FUTURE = TEST_NOW + timedelta(hours=1)


@pytest.mark.parametrize(
    ("job_status", "step", "expected", "retry_at"),
    [
        (JobStatus.RUNNING, Step.DOMAIN_PAID, JobItemStatus.PENDING, _FUTURE),
        (JobStatus.PAUSED_BUDGET, Step.DOMAIN_PAID, JobItemStatus.WAITING_BUDGET, None),
        (JobStatus.PAUSED_BUDGET, Step.VALIDATE_FREE, JobItemStatus.PENDING, _FUTURE),
        (JobStatus.CANCELLED, Step.DOMAIN_PAID, JobItemStatus.CANCELLED, None),
        (JobStatus.FAILED, Step.REGISTRY, JobItemStatus.CANCELLED, None),
    ],
)
def test_schedule_retry_tres_saidas_devolve_tentativa_e_soma_contadores(
    db_session: AsyncSession,
    run: Callable[..., Any],
    job_status: JobStatus,
    step: Step,
    expected: JobItemStatus,
    retry_at: datetime | None,
) -> None:
    job_id, company_id, item = _claim_one(run, db_session, step)
    run(jobs_repo.set_job_status(db_session, job_id, job_status, now=TEST_NOW))
    assert run(
        items_repo.schedule_retry(
            db_session,
            item,
            next_retry_at=_FUTURE,
            error_code="PROVIDER_TEMPORARY",
            now=TEST_NOW,
            refund_attempt=True,
            counters={"registry.active": 2},
        )
    )
    row = _item(run, db_session, job_id, company_id, step)
    assert (row.status, row.next_retry_at, row.locked_until) == (expected, retry_at, None)
    assert row.error_code == "PROVIDER_TEMPORARY"
    assert row.attempt_count == 0
    assert _counters(run, db_session, job_id) == {"registry.active": 2}
    assert run(items_repo.count_items_by_step_status(db_session, job_id)) == {(step, expected): 1}


def test_schedule_retry_sem_devolucao_mantem_tentativa(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, item = _claim_one(run, db_session)
    assert run(
        items_repo.schedule_retry(
            db_session, item, next_retry_at=None, error_code=None, now=TEST_NOW
        )
    )
    row = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert (row.status, row.attempt_count, row.error_code) == (JobItemStatus.PENDING, 1, None)


def test_schedule_retry_posse_perdida_em_job_cancelado_devolve_false(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, item = _claim_one(run, db_session)
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.CANCELLED, now=TEST_NOW))
    stale = replace(item, locked_until=item.locked_until - timedelta(seconds=1))
    assert not run(
        items_repo.schedule_retry(
            db_session,
            stale,
            next_retry_at=None,
            error_code="X_Y",
            now=TEST_NOW,
            refund_attempt=True,
            counters={"registry.active": 1},
        )
    )
    row = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert (row.status, row.locked_until, row.attempt_count) == (
        JobItemStatus.RUNNING,
        item.locked_until,
        1,
    )
    assert _counters(run, db_session, job_id) == {}


def _rows(
    run: Callable[..., Any], s: AsyncSession, job_id: uuid.UUID
) -> dict[tuple[uuid.UUID, Step], JobItemRow]:
    """Todos os itens do job, relidos de uma vez (as linhas valem juntas)."""
    run(s.flush())
    s.expire_all()
    found = run(s.scalars(select(JobItemRow).where(JobItemRow.job_id == job_id)))
    return {(r.company_id, r.step): r for r in found}


def test_park_paid_items_por_job(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id, cs = _queue(run, db_session, 5)
    run(items_repo.enqueue_items(db_session, job_id, cs[:4], Step.DOMAIN_PAID, now=TEST_NOW))
    run(items_repo.enqueue_items(db_session, job_id, cs[4:], Step.DOMAIN_FREE, now=TEST_NOW))
    claimed = {
        c.company_id: c
        for c in run(items_repo.claim_items(db_session, now=TEST_NOW, limit=10, job_id=job_id))
    }
    assert len(claimed) == 5
    assert run(
        items_repo.complete_item(
            db_session, claimed[cs[0]], status=JobItemStatus.DONE, now=TEST_NOW
        )
    )
    assert run(
        items_repo.fail_item(db_session, claimed[cs[1]], error_code="DOMAIN_X", now=TEST_NOW)
    )
    assert run(
        items_repo.schedule_retry(
            db_session,
            claimed[cs[2]],
            next_retry_at=_FUTURE,
            error_code="PROVIDER_TEMPORARY",
            now=TEST_NOW,
        )
    )
    # cs[3]: DOMAIN_PAID RUNNING vencido; cs[4]: DOMAIN_FREE RUNNING vencido
    assert run(items_repo.park_paid_items(db_session, job_id, now=_EXPIRED)) == 2
    found = _rows(run, db_session, job_id)
    rows = [found[(c, Step.DOMAIN_PAID if i < 4 else Step.DOMAIN_FREE)] for i, c in enumerate(cs)]
    assert rows[0].status == JobItemStatus.DONE
    assert rows[1].status == JobItemStatus.FAILED
    assert (rows[4].status, rows[4].locked_until is not None) == (JobItemStatus.RUNNING, True)
    pending = rows[2]
    assert (pending.status, pending.next_retry_at) == (JobItemStatus.WAITING_BUDGET, None)
    assert (pending.error_code, pending.attempt_count) == ("PROVIDER_TEMPORARY", 1)
    stuck = rows[3]
    assert (stuck.status, stuck.locked_until) == (JobItemStatus.WAITING_BUDGET, None)
    assert (stuck.attempt_count, stuck.updated_at) == (1, _EXPIRED)
    assert _counters(run, db_session, job_id) == {}
    assert run(items_repo.park_paid_items(db_session, job_id, now=_EXPIRED)) == 0


def test_park_paid_items_posse_valida_nao_e_tocada(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id, _ = _claim_one(run, db_session, Step.DOMAIN_PAID)
    assert run(items_repo.park_paid_items(db_session, job_id, now=TEST_NOW)) == 0
    row = _item(run, db_session, job_id, company_id, Step.DOMAIN_PAID)
    assert row.status == JobItemStatus.RUNNING


def test_park_paid_items_varredura_so_em_job_pausado(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    jobs = [_claim_one(run, db_session, Step.DOMAIN_PAID) for _ in range(3)]
    for (job_id, _, _), status in zip(
        jobs, (JobStatus.RUNNING, JobStatus.CANCELLED, JobStatus.PAUSED_BUDGET), strict=True
    ):
        run(jobs_repo.set_job_status(db_session, job_id, status, now=TEST_NOW))
    assert run(items_repo.park_paid_items(db_session, None, now=_EXPIRED)) == 1
    states = [_item(run, db_session, j, c, Step.DOMAIN_PAID).status for j, c, _ in jobs]
    assert states == [JobItemStatus.RUNNING, JobItemStatus.RUNNING, JobItemStatus.WAITING_BUDGET]
    assert run(items_repo.park_paid_items(db_session, None, now=_EXPIRED)) == 0


def test_cancel_open_items_por_job_preserva_terminais_e_posse_valida(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, cs = _queue(run, db_session, 4)
    run(items_repo.enqueue_items(db_session, job_id, cs, Step.REGISTRY, now=TEST_NOW))
    done, failed, running = run(
        items_repo.claim_items(db_session, now=TEST_NOW, limit=3, job_id=job_id)
    )
    assert run(items_repo.complete_item(db_session, done, status=JobItemStatus.DONE, now=TEST_NOW))
    assert run(items_repo.fail_item(db_session, failed, error_code="X_Y", now=TEST_NOW))
    # `running` ainda tem posse válida; a quarta empresa segue PENDING
    assert run(items_repo.cancel_open_items(db_session, job_id, now=TEST_NOW)) == 1
    assert run(items_repo.cancel_open_items(db_session, job_id, now=_EXPIRED)) == 1
    found = _rows(run, db_session, job_id)
    by = {c: found[(c, Step.REGISTRY)] for c in cs}
    assert by[done.company_id].status == JobItemStatus.DONE
    assert by[failed.company_id].status == JobItemStatus.FAILED
    row = by[running.company_id]
    assert (row.status, row.locked_until, row.next_retry_at) == (
        JobItemStatus.CANCELLED,
        None,
        None,
    )
    assert row.updated_at == _EXPIRED
    assert run(items_repo.cancel_open_items(db_session, job_id, now=_EXPIRED)) == 0


def test_cancel_open_items_varredura_so_em_job_fora_de_running_e_paused(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    jobs = [_claim_one(run, db_session) for _ in range(4)]
    statuses = (JobStatus.RUNNING, JobStatus.PAUSED_BUDGET, JobStatus.CANCELLED, JobStatus.FAILED)
    for (job_id, _, _), status in zip(jobs, statuses, strict=True):
        run(jobs_repo.set_job_status(db_session, job_id, status, now=TEST_NOW))
    assert run(items_repo.cancel_open_items(db_session, None, now=_EXPIRED)) == 2
    states = [_item(run, db_session, j, c, Step.REGISTRY).status for j, c, _ in jobs]
    assert states == [
        JobItemStatus.RUNNING,
        JobItemStatus.RUNNING,
        JobItemStatus.CANCELLED,
        JobItemStatus.CANCELLED,
    ]
    assert run(items_repo.cancel_open_items(db_session, None, now=_EXPIRED)) == 0


def test_has_open_free_items(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    job_id, companies = _queue(run, db_session, 2)
    assert not run(items_repo.has_open_free_items(db_session, job_id))
    run(items_repo.enqueue_items(db_session, job_id, companies, Step.DOMAIN_PAID, now=TEST_NOW))
    assert not run(items_repo.has_open_free_items(db_session, job_id))  # só etapa paga
    run(items_repo.enqueue_items(db_session, job_id, companies[:1], Step.DOMAIN_FREE, now=TEST_NOW))
    assert run(items_repo.has_open_free_items(db_session, job_id))  # PENDING
    claimed = run(items_repo.claim_items(db_session, now=TEST_NOW, limit=3, job_id=job_id))
    (item,) = [c for c in claimed if c.step == Step.DOMAIN_FREE]
    assert run(items_repo.has_open_free_items(db_session, job_id))  # RUNNING
    run(items_repo.complete_item(db_session, item, status=JobItemStatus.DONE, now=TEST_NOW))
    assert not run(items_repo.has_open_free_items(db_session, job_id))  # DONE


def _committed_claimed(
    f: Any, run: Callable[..., Any], step: Step
) -> tuple[uuid.UUID, uuid.UUID, Any]:
    async def _setup() -> tuple[uuid.UUID, uuid.UUID, Any]:
        async with f() as s:
            import_id, _ = await imports_repo.create_import(
                s, kind=ImportKind.COMPANIES, filename="a.csv", sha256=SHA, now=TEST_NOW
            )
            data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("1"))
            job_id, _ = await jobs_repo.create_job(s, data, now=TEST_NOW)
            await jobs_repo.set_job_status(s, job_id, JobStatus.RUNNING, now=TEST_NOW)
            company_id, _ = await companies_repo.upsert_company(
                s, CompanyUpsert(cnpj=CnpjFactory(5).numeric(), import_id=import_id), now=TEST_NOW
            )
            await items_repo.enqueue_items(s, job_id, [company_id], step, now=TEST_NOW)
            (item,) = await items_repo.claim_items(s, now=TEST_NOW, limit=1)
            await s.commit()
            return cast(uuid.UUID, job_id), cast(uuid.UUID, company_id), item

    return run(_setup())  # type: ignore[no-any-return]


async def _blocked_until_commit(
    f: Any, job_id: uuid.UUID, work: Callable[[AsyncSession], Any]
) -> Any:
    """A cancela sem confirmar; B (`work`) deve bloquear; A confirma; devolve o resultado de B."""
    async with f() as a, f() as b:
        await jobs_repo.set_job_status(a, job_id, JobStatus.CANCELLED, now=TEST_NOW)
        task = asyncio.ensure_future(work(b))
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(asyncio.shield(task), 0.5)
        await a.commit()
        result = await asyncio.wait_for(task, 10)
        await b.commit()
        return result


def _committed_items(f: Any, run: Callable[..., Any], job_id: uuid.UUID) -> list[JobItemRow]:
    async def _read() -> list[JobItemRow]:
        async with f() as s:
            return list(await s.scalars(select(JobItemRow).where(JobItemRow.job_id == job_id)))

    return run(_read())  # type: ignore[no-any-return]


def test_corrida_v07_schedule_retry_espera_o_cancelamento(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory
    job_id, _, item = _committed_claimed(f, run, Step.REGISTRY)

    async def _retry(s: AsyncSession) -> bool:
        return await items_repo.schedule_retry(
            s, item, next_retry_at=_FUTURE, error_code="PROVIDER_TEMPORARY", now=TEST_NOW
        )

    assert run(_blocked_until_commit(f, job_id, _retry)) is True
    (row,) = _committed_items(f, run, job_id)
    assert (row.status, row.next_retry_at, row.locked_until) == (
        JobItemStatus.CANCELLED,
        None,
        None,
    )


def test_corrida_v07_complete_item_nao_cria_etapa_em_job_cancelado(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory
    job_id, _, item = _committed_claimed(f, run, Step.REGISTRY)

    async def _complete(s: AsyncSession) -> bool:
        return await items_repo.complete_item(
            s, item, status=JobItemStatus.DONE, now=TEST_NOW, next_step=Step.DOMAIN_FREE
        )

    assert run(_blocked_until_commit(f, job_id, _complete)) is True
    (row,) = _committed_items(f, run, job_id)
    assert (row.step, row.status) == (Step.REGISTRY, JobItemStatus.DONE)


# ---------- ADR-0007: vínculos, concorrência e autoridade (R17, R26, R34) ----------
# As sondas da revisão adversarial, com a asserção invertida (spec 00 §8).

_W = DomainLinkKind.WEBSITE
_RR = DomainLinkStatus.REVIEW_REQUIRED
_CONF = DomainLinkStatus.CONFIRMED
_REJ = DomainLinkStatus.REJECTED


def _dec(
    cid: Any,
    did: Any,
    status: DomainLinkStatus,
    by: DecidedBy,
    reasons: tuple[str, ...] = ("R1",),
    source: DomainSource = DomainSource.HEURISTIC,
) -> LinkDecision:
    return LinkDecision(
        company_id=cid,
        domain_id=did,
        kind=_W,
        source=source,
        status=status,
        decided_by=by,
        reasons=reasons,
        confidence=0.9,
    )


def _ev7(
    did: Any,
    cid: Any,
    excerpt: str = "trecho",
    url: str = "https://empresa.example/",
    kind: EvidenceKind = EvidenceKind.CNPJ_OTHER_ROOT,
) -> EvidenceCreate:
    return EvidenceCreate(
        domain_id=did,
        company_id=cid,
        source_type=EvidenceSourceType.PAGE_TEXT,
        kind=kind,
        source_url=url,
        excerpt=excerpt,
        captured_at=TEST_NOW,
    )


def _add_ev(run: Callable[..., Any], s: AsyncSession, data: EvidenceCreate) -> Any:
    return run(evidence_repo.add_evidence(s, data, now=TEST_NOW))


def _link(run: Callable[..., Any], s: AsyncSession, cid: Any, did: Any) -> CompanyDomainRow:
    link = run(links_repo.get_link(s, cid, did, _W))
    assert link is not None
    return cast(CompanyDomainRow, link)


def test_adr7_p3_llm_nao_reconfirma_apos_mark_shared(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    _state(run, s, cid, did, _CONF, DecidedBy.RULE)
    run(domains_repo.mark_shared(s, did, SharedReason.LINK_ROOT_COUNT, now=_LATER))
    assert _status(run, s, cid, did) == (_RR, DecidedBy.RULE)
    ok = _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM, ("LLM",)), _LATER)
    assert ok is False
    assert _status(run, s, cid, did) == (_RR, DecidedBy.RULE)
    assert "DOMAIN_SHARED" in _link(run, s, cid, did).reasons
    assert _company_state(run, s, cid) == CompanyDomainState.REVIEW_REQUIRED


def test_adr7_p3b_dominio_compartilhado_so_humano_confirma(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    run(domains_repo.mark_shared(s, did, SharedReason.MANUAL, now=TEST_NOW))
    # sem vínculo ainda: o LLM não cria e a regra não confirma
    assert not _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM), _LATER)
    assert run(links_repo.get_link(s, cid, did, _W)) is None
    assert not _decide(run, s, _dec(cid, did, _CONF, DecidedBy.RULE), _LATER)
    assert run(links_repo.get_link(s, cid, did, _W)) is None
    # D1: REVIEW_REQUIRED por RULE em domínio compartilhado
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE), _LATER)
    assert not _decide(run, s, _dec(cid, did, _CONF, DecidedBy.RULE), _LATER)
    assert not _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM), _LATER)
    assert _status(run, s, cid, did) == (_RR, DecidedBy.RULE)
    assert _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE), _LATER)
    assert _decide(run, s, _dec(cid, did, _CONF, DecidedBy.HUMAN), _LATER)
    assert _status(run, s, cid, did) == (_CONF, DecidedBy.HUMAN)


def test_adr7_p4_llm_nao_cria_nem_decide_candidate(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    informed = _dec(cid, did, _CONF, DecidedBy.LLM, source=DomainSource.INFORMED)
    assert not _decide(run, s, informed)
    assert run(links_repo.get_link(s, cid, did, _W)) is None
    other = run(domains_repo.get_or_create_domain(s, "outra.example"))
    run(links_repo.propose_link(s, _proposal(cid, other.id, DomainSource.SEARCH), now=TEST_NOW))
    assert not _decide(run, s, _dec(cid, other.id, _CONF, DecidedBy.LLM))
    link = _link(run, s, cid, other.id)
    assert (link.status, link.decided_by) == (DomainLinkStatus.CANDIDATE, None)


def test_adr7_d2_llm_so_na_zona_cinzenta(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    # CONFIRMED e REJECTED por RULE: o LLM não mexe
    for fqdn, status in (("c.example", _CONF), ("r.example", _REJ)):
        d = run(domains_repo.get_or_create_domain(s, fqdn)).id
        _state(run, s, cid, d, status, DecidedBy.RULE)
        assert not _decide(run, s, _dec(cid, d, _REJ, DecidedBy.LLM), _LATER)
        assert not _decide(run, s, _dec(cid, d, _CONF, DecidedBy.LLM), _LATER)
        assert _status(run, s, cid, d) == (status, DecidedBy.RULE)
    # por HUMAN também não
    h = run(domains_repo.get_or_create_domain(s, "h.example")).id
    _state(run, s, cid, h, _RR, DecidedBy.HUMAN)
    assert not _decide(run, s, _dec(cid, h, _REJ, DecidedBy.LLM), _LATER)
    # REVIEW_REQUIRED por RULE sem DOMAIN_SHARED: zona cinzenta, e depois a condição (b)
    run(links_repo.propose_link(s, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW))
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE))
    assert _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM), _LATER)
    assert _decide(run, s, _dec(cid, did, _REJ, DecidedBy.LLM), _LATER)
    assert _status(run, s, cid, did) == (_REJ, DecidedBy.LLM)


def test_adr7_d2_llm_sem_vinculo_rebaixado_por_compartilhamento(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    _state(run, s, cid, did, _CONF, DecidedBy.RULE)
    run(domains_repo.mark_shared(s, did, SharedReason.MANUAL, now=TEST_NOW))
    assert not _decide(run, s, _dec(cid, did, _REJ, DecidedBy.LLM), _LATER)
    assert not _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM), _LATER)
    # P6: vínculo do LLM rebaixado por mark_shared aceita decisão do LLM, nunca CONFIRMED
    c2, d2 = _link_setup(run, s, make_company, "p6.example")
    _confirmed_by_llm(run, s, c2, d2)
    run(domains_repo.mark_shared(s, d2, SharedReason.MANUAL, now=_LATER))
    assert _status(run, s, c2, d2) == (_RR, DecidedBy.LLM)
    assert not _decide(run, s, _dec(c2, d2, _CONF, DecidedBy.LLM), _LATER)
    assert _decide(run, s, _dec(c2, d2, _REJ, DecidedBy.LLM), _LATER)


def test_adr7_d2_motivos_do_compartilhamento(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    _state(run, s, cid, did, _CONF, DecidedBy.RULE)
    before = _link(run, s, cid, did)
    decided_at = before.checked_at
    run(domains_repo.mark_shared(s, did, SharedReason.MANUAL, now=_LATER))
    link = _link(run, s, cid, did)
    assert link.reasons == ["R1", "DOMAIN_SHARED"]
    assert (link.decided_by, link.checked_at) == (DecidedBy.RULE, decided_at)
    assert _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE, ("R2",)), _LATER)
    assert _link(run, s, cid, did).reasons == ["R2", "DOMAIN_SHARED"]
    assert _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE, ("DOMAIN_SHARED", "R2")), _LATER)
    assert _link(run, s, cid, did).reasons == ["DOMAIN_SHARED", "R2"]
    # HUMAN também mantém o motivo
    assert _decide(run, s, _dec(cid, did, _REJ, DecidedBy.HUMAN, ("manual_review",)), _LATER)
    assert _link(run, s, cid, did).reasons == ["manual_review", "DOMAIN_SHARED"]
    # em domínio não compartilhado as reasons são substituídas por inteiro
    c2, d2 = _link_setup(run, s, make_company, "livre.example")
    _state(run, s, c2, d2, _CONF, DecidedBy.RULE)
    assert _decide(run, s, _dec(c2, d2, _REJ, DecidedBy.RULE, ("R9",)), _LATER)
    assert _link(run, s, c2, d2).reasons == ["R9"]


def _evidence_of(run: Callable[..., Any], s: AsyncSession, link_id: Any) -> list[Any]:
    rows = run(
        s.execute(
            select(CompanyDomainEvidenceRow.evidence_id).where(
                CompanyDomainEvidenceRow.company_domain_id == link_id
            )
        )
    )
    return list(rows.scalars())


def test_adr7_d4_attach_evidence_confere_dominio_e_empresa(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    other_c = make_company(name="Outra SA").id
    other_d = run(domains_repo.get_or_create_domain(s, "alheio.example")).id
    link_id = run(
        links_repo.propose_link(s, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )
    good = _add_ev(run, s, _ev7(did, cid, "boa"))
    no_company = _add_ev(run, s, _ev7(did, None, "sem empresa"))
    other_domain = _add_ev(run, s, _ev7(other_d, cid, "TRECHO-OUTRO-DOMINIO"))
    other_company = _add_ev(run, s, _ev7(did, other_c, "TRECHO-OUTRA-EMPRESA"))
    for bad in (other_domain, other_company, uuid.uuid4()):
        with pytest.raises(ValueError, match="evidence does not belong to link") as info:
            run(links_repo.attach_evidence(s, link_id, [good, bad]))
        text = str(info.value)
        assert not any(x in text for x in (str(bad), str(link_id), "TRECHO"))
        assert _evidence_of(run, s, link_id) == []  # nenhuma ligação, nem a válida
    with pytest.raises(ValueError, match="evidence does not belong to link") as info:
        run(links_repo.attach_evidence(s, uuid.uuid4(), [good]))
    run(links_repo.attach_evidence(s, link_id, [no_company]))
    assert _evidence_of(run, s, link_id) == [no_company]
    run(links_repo.attach_evidence(s, link_id, []))


def _seq(run: Callable[..., Any], s: AsyncSession, link_id: Any, evidence_id: Any) -> int:
    value = run(
        s.scalar(
            select(CompanyDomainEvidenceRow.seq).where(
                CompanyDomainEvidenceRow.company_domain_id == link_id,
                CompanyDomainEvidenceRow.evidence_id == evidence_id,
            )
        )
    )
    return cast(int, value)


def test_adr7_d5_seq_na_decisao(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    link_id = run(
        links_repo.propose_link(s, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )
    assert _link(run, s, cid, did).evidence_seq_at_decision is None
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE))
    assert _link(run, s, cid, did).evidence_seq_at_decision == 0
    e1 = _add_ev(run, s, _ev7(did, cid, "um"))
    e2 = _add_ev(run, s, _ev7(did, cid, "dois"))
    run(links_repo.attach_evidence(s, link_id, [e1, e2]))
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE))
    top = max(_seq(run, s, link_id, e1), _seq(run, s, link_id, e2))
    assert _link(run, s, cid, did).evidence_seq_at_decision == top


def test_adr7_p6a_evidencia_que_sustentou_a_decisao_nao_e_nova(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    link_id = run(
        links_repo.propose_link(s, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE))
    e = _add_ev(run, s, _ev7(did, cid, "sustenta"))
    run(links_repo.attach_evidence(s, link_id, [e]))
    # o `now` do chamador está atrasado em relação à leitura; a evidência ligou antes de decidir
    assert _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM), TEST_NOW)
    assert not _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE), _LATER)
    assert _status(run, s, cid, did) == (_CONF, DecidedBy.LLM)


def test_adr7_p6b_limitacao_aceita_evidencia_ligada_antes_da_gravacao_do_llm(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    link_id = run(
        links_repo.propose_link(s, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE))
    # a regra lê a página e liga a contradição; o LLM, lento, grava sem tê-la visto
    e = _add_ev(run, s, _ev7(did, cid, "CNPJ de outra raiz"))
    run(links_repo.attach_evidence(s, link_id, [e]))
    assert _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM), TEST_NOW + timedelta(seconds=30))
    assert not _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE), _LATER)
    # reler a mesma página não ajuda: `add_evidence` deduplica e `attach_evidence` não cria `seq`
    assert _add_ev(run, s, _ev7(did, cid, "CNPJ de outra raiz")) == e
    run(links_repo.attach_evidence(s, link_id, [e]))
    assert not _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE), _LATER)
    assert _status(run, s, cid, did) == (_CONF, DecidedBy.LLM)
    # depois de a regra rebaixar com evidência nova e o LLM reconfirmar, ela não conta mais
    new = _add_ev(run, s, _ev7(did, cid, "contradição nova"))
    run(links_repo.attach_evidence(s, link_id, [new]))
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE), _LATER)
    assert _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM), _LATER)
    assert not _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE), _LATER)


def test_adr7_p6c_captured_at_futuro_e_recusado_e_data_nao_conta(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    future = _ev7(did, cid, "futuro")
    with pytest.raises(ValueError, match="captured_at in the future") as info:
        run(
            evidence_repo.add_evidence(
                s, replace(future, captured_at=TEST_NOW + timedelta(seconds=1)), now=TEST_NOW
            )
        )
    assert "futuro" not in str(info.value)
    # captured_at == now é aceito, e captured_at antigo não impede a evidência de ser nova
    ok = run(evidence_repo.add_evidence(s, future, now=TEST_NOW))
    link_id = _confirmed_by_llm(run, s, cid, did)
    run(links_repo.attach_evidence(s, link_id, [ok]))
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE), TEST_NOW - timedelta(days=1))


def test_adr7_p5_evidencia_de_outro_dominio_ou_empresa_nao_abre_a_guarda(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    link_id = _confirmed_by_llm(run, s, cid, did)
    other_c = make_company(name="Outra SA").id
    other_d = run(domains_repo.get_or_create_domain(s, "alheio.example")).id
    foreign = _add_ev(run, s, _ev7(other_d, other_c, "alheia", "https://alheio.example/"))
    with pytest.raises(ValueError, match="evidence does not belong to link"):
        run(links_repo.attach_evidence(s, link_id, [foreign]))
    assert not _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE), _LATER)
    assert _status(run, s, cid, did) == (_CONF, DecidedBy.LLM)


def test_adr7_p8_dois_passos_da_regra_e_aviso_da_t3(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    link_id = _confirmed_by_llm(run, s, cid, did)
    assert not _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE), _LATER)
    # sem mudança de contrato (ADR-0007, avisos para a T3): a regra confirma sobre o LLM
    # (R26: RULE >= LLM), vira dona da decisão e a guarda deixa de valer (a T3 trata como um só)
    assert _decide(run, s, _dec(cid, did, _CONF, DecidedBy.RULE), _LATER)
    assert _decide(run, s, _dec(cid, did, _REJ, DecidedBy.RULE), _LATER)
    # o que a guarda protege é a decisão do LLM; ela segue exigindo evidência nova
    c2, d2 = _link_setup(run, s, make_company, "dois.example")
    l2 = _confirmed_by_llm(run, s, c2, d2)
    e = _add_ev(run, s, _ev7(d2, c2, "nova"))
    run(links_repo.attach_evidence(s, l2, [e]))
    assert _decide(run, s, _dec(c2, d2, _REJ, DecidedBy.RULE), _LATER)
    assert link_id != l2


def test_adr7_p9_d7_reasons_por_rule_e_llm(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    pii = '=HYPERLINK("http://evil") contato: joao.silva@empresa.example 11 99999-0000'
    run(links_repo.propose_link(s, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW))
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE))
    for by in (DecidedBy.RULE, DecidedBy.LLM):
        too_many = tuple(f"R{i}" for i in range(11))
        ten = tuple(f"R{i}" for i in range(10))
        with pytest.raises(ValueError, match="invalid reasons"):
            run(links_repo.decide_link(s, _dec(cid, did, _RR, by, too_many), now=TEST_NOW))
        assert _decide(run, s, _dec(cid, did, _RR, by, ten))
        for bad in (
            "a",
            "manual_review",
            "A B",
            "x y",
            "A:b c",
            "A:b=c",
            "A:b+c",
            'A:"b"',
            "A:b\n",
            "1A",
            "_A",
            "",
            "A" * 41,
            "A:",
            pii,
            "A:" + "b" * 254,
            "A:b:c",
            "a@b.example",
            "=HYPERLINK(1)",
        ):
            with pytest.raises(ValueError, match="invalid reasons") as info:
                run(links_repo.decide_link(s, _dec(cid, did, _RR, by, ("R1", bad)), now=TEST_NOW))
            assert str(info.value) == "invalid reasons"
            assert _link(run, s, cid, did).reasons == list(ten)
        for good in (
            "A" * 40,
            "R1",
            "BLOCKLISTED:news",
            "BLOCKLISTED:SOCIAL",
            "CORROBORATION:CITY_STATE",
            "NAME_SCORE:0.92",
            "REDIRECTED_FROM:empresa.example",
            "A:" + "b" * 253,
        ):
            assert _decide(run, s, _dec(cid, did, _RR, by, (good,)))
            assert _link(run, s, cid, did).reasons == [good]
    with pytest.raises(ValueError, match="invalid reasons"):
        run(links_repo.decide_link(s, _dec(cid, did, _RR, DecidedBy.RULE, (1,)), now=TEST_NOW))  # type: ignore[arg-type]


def test_adr7_d7_reasons_por_human(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    with pytest.raises(ValueError, match="invalid reasons"):
        run(
            links_repo.decide_link(
                s,
                _dec(cid, did, _RR, DecidedBy.HUMAN, tuple("x" * 3 for _ in range(11))),
                now=TEST_NOW,
            )
        )
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.HUMAN, ("m" * 500,)))
    for bad in ("m" * 501, "", "a\nb", "a\tb", "a\x00b", "a\x1fb", "a\x7fb", "a\x85b"):
        with pytest.raises(ValueError, match="invalid reasons") as info:
            run(
                links_repo.decide_link(
                    s, _dec(cid, did, _RR, DecidedBy.HUMAN, (bad,)), now=TEST_NOW
                )
            )
        assert str(info.value) == "invalid reasons"
    for good in ("manual_review", "manual_note: texto livre com espaço"):
        assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.HUMAN, (good,)))
        assert _link(run, s, cid, did).reasons == [good]
    assert run(links_repo.get_link(s, cid, did, _W)) is not None


def test_adr7_p7_add_evidence_recusa_nulo_e_separador_sem_ecoar(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    pii = "fale com maria.souza@empresa.example"
    for sep in ("\x00", "\x1f"):
        for data in (
            _ev7(did, cid, pii + sep),
            _ev7(did, cid, "ok", url="https://empresa.example/" + sep + "maria.souza"),
        ):
            with pytest.raises(ValueError, match="invalid evidence text") as info:
                run(evidence_repo.add_evidence(s, data, now=TEST_NOW))
            assert "maria.souza" not in str(info.value)
    assert run(s.scalar(select(func.count()).select_from(EvidenceRow))) == 0


def test_adr7_p7b_fk_invalida_nao_carrega_o_trecho(db_engine: Any, run: Callable[..., Any]) -> None:
    from sqlalchemy.exc import IntegrityError

    from app.core.db import create_engine, create_session_factory
    from tests.conftest import TEST_DATABASE_URL

    async def _go() -> str:
        engine = create_engine(TEST_DATABASE_URL)
        try:
            async with create_session_factory(engine)() as s:
                data = _ev7(uuid.uuid4(), None, "fale com maria.souza@empresa.example")
                with pytest.raises(IntegrityError) as info:
                    await evidence_repo.add_evidence(s, data, now=TEST_NOW)
                return str(info.value)
        finally:
            await engine.dispose()

    assert "maria.souza" not in run(_go())


def test_adr7_d8_content_hash_com_separador_de_unidade(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    a = _add_ev(run, s, _ev7(did, cid, "z", "https://a.example/x|y"))
    b = _add_ev(run, s, _ev7(did, cid, "y|z", "https://a.example/x"))
    assert a != b
    row = _evidence_row(run, s, b)
    assert row is not None
    expected = hashlib.sha256(
        "\x1f".join([row.kind.value, "https://a.example/x", "y|z"]).encode()
    ).hexdigest()
    assert row.content_hash == expected


def _contact_evidence(
    run: Callable[..., Any], s: AsyncSession, did: Any, excerpt: str, email: str
) -> Any:
    ev = _add_ev(
        run,
        s,
        _ev7(did, None, excerpt, "https://empresa.example/contato", EvidenceKind.CONTACT_PUBLISHED),
    )
    _upsert(
        run,
        s,
        _contact(normalized_value=email, origin=ContactOrigin.SITE, domain_id=did, evidence_id=ev),
    )
    return ev


def test_adr7_d9_supressao_funde_evidencias_iguais_apos_redacao(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    link_id = _state(run, s, cid, did, _CONF, DecidedBy.RULE)
    e1 = _contact_evidence(run, s, did, "Fale com vendas@empresa.example", "vendas@empresa.example")
    e2 = _contact_evidence(
        run, s, did, "Fale com compras@empresa.example", "compras@empresa.example"
    )
    run(links_repo.attach_evidence(s, link_id, [e1, e2]))
    third = _upsert(
        run,
        s,
        _contact(
            normalized_value="outro@x.example",
            origin=ContactOrigin.SITE,
            domain_id=did,
            evidence_id=e2,
        ),
    )
    _suppress(run, s, "vendas@empresa.example")
    out = _suppress(run, s, "compras@empresa.example")
    assert (out.evidence_deleted, out.evidence_redacted) == (1, 0)
    rows = run(s.execute(select(EvidenceRow).where(EvidenceRow.domain_id == did))).scalars().all()
    assert [r.excerpt for r in rows] == ["[suprimido]"]
    assert len(_evidence_of(run, s, link_id)) == 1
    assert _contact_row(run, s, third).evidence_id == rows[0].id


def test_adr7_p8_fusao_herda_seq_e_nao_abre_a_guarda(
    db_session: AsyncSession, run: Callable[..., Any], make_company: Callable[..., CompanyRow]
) -> None:
    s = db_session
    cid, did = _link_setup(run, s, make_company)
    link_id = run(
        links_repo.propose_link(s, _proposal(cid, did, DomainSource.SEARCH), now=TEST_NOW)
    )
    e1 = _contact_evidence(run, s, did, "Fale com vendas@empresa.example", "vendas@empresa.example")
    _upsert(  # mantém e1 em uso depois que o primeiro e-mail for suprimido
        run,
        s,
        _contact(
            normalized_value="outro@x.example",
            origin=ContactOrigin.SITE,
            domain_id=did,
            evidence_id=e1,
        ),
    )
    e2 = _contact_evidence(
        run, s, did, "Fale com compras@empresa.example", "compras@empresa.example"
    )
    run(links_repo.attach_evidence(s, link_id, [e2]))
    seq2 = _seq(run, s, link_id, e2)
    assert _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE))
    assert _decide(run, s, _dec(cid, did, _CONF, DecidedBy.LLM))
    _suppress(run, s, "vendas@empresa.example")
    _suppress(run, s, "compras@empresa.example")
    assert _evidence_of(run, s, link_id) == [e1]
    assert _seq(run, s, link_id, e1) == seq2  # a ligação movida herda o `seq` da apagada
    assert not _decide(run, s, _dec(cid, did, _RR, DecidedBy.RULE), _LATER)


def test_adr7_d10_finished_at_vale_a_primeira_data(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _job(run, db_session)
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.RUNNING, now=TEST_NOW))
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.PAUSED_BUDGET, now=TEST_NOW))
    assert run(jobs_repo.mark_job_finished(db_session, job_id, now=TEST_NOW))
    later = TEST_NOW + timedelta(seconds=60)
    assert run(jobs_repo.set_job_status(db_session, job_id, JobStatus.CANCELLED, now=later))
    row = _get_job(run, db_session, job_id)
    assert (row.status, row.finished_at) == (JobStatus.CANCELLED, TEST_NOW)
    other = _job(run, db_session)
    run(jobs_repo.set_job_status(db_session, other, JobStatus.RUNNING, now=TEST_NOW))
    assert run(jobs_repo.set_job_status(db_session, other, JobStatus.COMPLETED, now=TEST_NOW))
    assert _get_job(run, db_session, other).finished_at == TEST_NOW


# ---------- concorrência (D1, D3): duas transações reais ----------


async def _seed_links(
    factory: Any, n_companies: int, n_domains: int, seed: int
) -> tuple[list[Any], list[Any]]:
    cnpjs = CnpjFactory(seed)
    async with factory() as s:
        import_id, _ = await imports_repo.create_import(
            s,
            kind=ImportKind.COMPANIES,
            filename="x.csv",
            sha256=uuid.uuid4().hex * 2,
            now=TEST_NOW,
        )
        cids = []
        for _ in range(n_companies):
            cid, _ = await companies_repo.upsert_company(
                s, CompanyUpsert(cnpj=cnpjs.numeric(), import_id=import_id), now=TEST_NOW
            )
            cids.append(cid)
        dids = [
            (await domains_repo.get_or_create_domain(s, f"d{i}.example")).id
            for i in range(n_domains)
        ]
        await s.commit()
    return cids, dids


async def _blocked(task: asyncio.Task[Any]) -> bool:
    """Verdadeiro se a tarefa ainda não terminou depois de 0,5 s (esperando uma trava)."""
    done, _ = await asyncio.wait({task}, timeout=0.5)
    return not done


async def _final(factory: Any, cid: Any) -> tuple[set[DomainLinkStatus], CompanyDomainState]:
    async with factory() as s:
        statuses = set(
            (
                await s.execute(
                    select(CompanyDomainRow.status).where(CompanyDomainRow.company_id == cid)
                )
            ).scalars()
        )
        state = (
            await s.execute(select(CompanyRow.domain_state).where(CompanyRow.id == cid))
        ).scalar_one()
    return statuses, state


def test_adr7_p1_dois_rejeitam_vinculos_diferentes_da_mesma_empresa(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory

    async def go() -> tuple[bool, set[DomainLinkStatus], CompanyDomainState]:
        (cid,), (d1, d2) = await _seed_links(f, 1, 2, 1)
        async with f() as s:
            for d in (d1, d2):
                assert await links_repo.decide_link(
                    s, _dec(cid, d, _CONF, DecidedBy.RULE), now=TEST_NOW
                )
            await links_repo.recompute_company_domain_state(s, cid, now=TEST_NOW)
            await s.commit()
        a, b = f(), f()
        try:
            assert await links_repo.decide_link(a, _dec(cid, d1, _REJ, DecidedBy.RULE), now=_LATER)
            tb = asyncio.create_task(
                links_repo.decide_link(b, _dec(cid, d2, _REJ, DecidedBy.RULE), now=_LATER)
            )
            blocked = await _blocked(tb)
            await a.commit()
            assert await tb
            await b.commit()
        finally:
            await a.close()
            await b.close()
        return (blocked, *await _final(f, cid))

    blocked, statuses, state = run(go())
    assert blocked
    assert statuses == {_REJ}
    assert state == CompanyDomainState.FREE_EXHAUSTED


def test_adr7_p10_estado_da_empresa_nao_fica_para_tras(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory

    async def go() -> tuple[bool, set[DomainLinkStatus], CompanyDomainState]:
        (cid,), (d1, d2) = await _seed_links(f, 1, 2, 2)
        async with f() as s:
            assert await links_repo.decide_link(
                s, _dec(cid, d1, _CONF, DecidedBy.RULE), now=TEST_NOW
            )
            await links_repo.recompute_company_domain_state(s, cid, now=TEST_NOW)
            await s.commit()
        a, b = f(), f()
        try:
            assert await links_repo.decide_link(b, _dec(cid, d2, _CONF, DecidedBy.RULE), now=_LATER)
            await links_repo.recompute_company_domain_state(b, cid, now=_LATER)
            ta = asyncio.create_task(
                links_repo.decide_link(a, _dec(cid, d1, _REJ, DecidedBy.RULE), now=_LATER)
            )
            blocked = await _blocked(ta)
            await b.commit()
            assert await ta
            await a.commit()
        finally:
            await a.close()
            await b.close()
        return (blocked, *await _final(f, cid))

    blocked, statuses, state = run(go())
    assert blocked
    assert statuses == {_CONF, _REJ}
    assert state == CompanyDomainState.CONFIRMED


def test_adr7_p2_mark_shared_espera_a_decisao_em_andamento(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory

    async def go() -> tuple[bool, list[Any], Any, Any, bool, CompanyDomainState, Any]:
        (cid,), (d1,) = await _seed_links(f, 1, 1, 3)
        async with f() as s:
            await links_repo.propose_link(s, _proposal(cid, d1, DomainSource.SEARCH), now=TEST_NOW)
            await s.commit()
        a, b = f(), f()
        try:
            assert await links_repo.decide_link(a, _dec(cid, d1, _CONF, DecidedBy.RULE), now=_LATER)
            await links_repo.recompute_company_domain_state(a, cid, now=_LATER)
            tb = asyncio.create_task(
                domains_repo.mark_shared(b, d1, SharedReason.LINK_ROOT_COUNT, now=_LATER)
            )
            blocked = await _blocked(tb)
            await a.commit()
            affected = await tb
            await b.commit()
        finally:
            await a.close()
            await b.close()
        async with f() as s:
            link = await links_repo.get_link(s, cid, d1, _W)
            dom = await s.get(DomainRow, d1)
            state = (
                await s.execute(select(CompanyRow.domain_state).where(CompanyRow.id == cid))
            ).scalar_one()
        assert link is not None
        assert dom is not None
        return blocked, affected, link.status, link.reasons, dom.is_shared, state, cid

    blocked, affected, status, reasons, shared, state, cid = run(go())
    assert blocked
    assert affected == [cid]
    assert (status, shared) == (_RR, True)
    assert "DOMAIN_SHARED" in reasons
    assert state != CompanyDomainState.CONFIRMED


def test_adr7_d3_mark_shared_concorrente_com_decide_link_da_mesma_empresa(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    """A decide_link (LLM confirmaria) não pode ganhar do mark_shared: o final é sempre coerente."""
    f = committed_session_factory

    async def go() -> tuple[DomainLinkStatus, bool, CompanyDomainState]:
        (cid,), (d1,) = await _seed_links(f, 1, 1, 4)
        async with f() as s:
            await links_repo.propose_link(s, _proposal(cid, d1, DomainSource.SEARCH), now=TEST_NOW)
            assert await links_repo.decide_link(s, _dec(cid, d1, _RR, DecidedBy.RULE), now=TEST_NOW)
            await links_repo.recompute_company_domain_state(s, cid, now=TEST_NOW)
            await s.commit()
        a, b = f(), f()
        try:
            await domains_repo.mark_shared(a, d1, SharedReason.MANUAL, now=_LATER)
            tb = asyncio.create_task(
                links_repo.decide_link(b, _dec(cid, d1, _CONF, DecidedBy.LLM), now=_LATER)
            )
            await _blocked(tb)
            await a.commit()
            assert await tb is False
            await b.commit()
        finally:
            await a.close()
            await b.close()
        statuses, state = await _final(f, cid)
        async with f() as s:
            dom = await s.get(DomainRow, d1)
        assert dom is not None
        return next(iter(statuses)), dom.is_shared, state

    status, shared, state = run(go())
    assert (status, shared) == (_RR, True)
    assert state == CompanyDomainState.REVIEW_REQUIRED


# --- worker mínimo (F0-43; R21, R23, R32, R33) ---


def _worker_job(
    run: Callable[..., Any],
    s: AsyncSession,
    cnpj_factory: CnpjFactory,
    companies: int,
    **campos: Any,
) -> tuple[uuid.UUID, uuid.UUID, list[uuid.UUID]]:
    import_id, _ = _create(run, s)
    ids = [
        run(companies_repo.upsert_company(s, _up(import_id, cnpj_factory.numeric()), now=TEST_NOW))[
            0
        ]
        for _ in range(companies)
    ]
    data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("10"), **campos)
    job_id, _ = run(jobs_repo.create_job(s, data, now=TEST_NOW))
    return job_id, import_id, ids


def _items(run: Callable[..., Any], s: AsyncSession, job_id: uuid.UUID) -> list[JobItemRow]:
    run(s.flush())
    s.expire_all()
    rows = run(s.scalars(select(JobItemRow).where(JobItemRow.job_id == job_id)))
    return list(rows)


def test_run_until_idle_max_items_executa_um_item(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 2)
    assert run(run_until_idle(deps, handlers, max_items=1)) == 1
    done = [i for i in _items(run, db_session, job_id) if i.status == JobItemStatus.DONE]
    assert len(done) == 1
    assert _get_job(run, db_session, job_id).status == JobStatus.RUNNING


def test_run_until_idle_item_pendente_com_retry_futuro_segura_o_fim(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, (company_id,) = _worker_job(run, db_session, cnpj_factory, 1)
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.RUNNING, now=TEST_NOW))
    run(jobs_repo.set_seed_progress(db_session, job_id, cursor=None, done=True, now=TEST_NOW))
    run(items_repo.enqueue_items(db_session, job_id, [company_id], Step.REGISTRY, now=TEST_NOW))
    run(
        db_session.execute(
            update(JobItemRow)
            .where(JobItemRow.job_id == job_id)
            .values(next_retry_at=TEST_NOW + timedelta(hours=1))
        )
    )
    assert run(run_until_idle(deps, handlers)) == 0
    job = _get_job(run, db_session, job_id)
    assert (job.status, job.finished_at) == (JobStatus.RUNNING, None)
    assert [i.status for i in _items(run, db_session, job_id)] == [JobItemStatus.PENDING]


def test_run_until_idle_max_companies_semeia_uma_empresa_so(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 3, max_companies=1)
    run(run_until_idle(deps, handlers))
    items = _items(run, db_session, job_id)
    assert len({i.company_id for i in items}) == 1
    job = _get_job(run, db_session, job_id)
    assert (job.status, job.seeded_at is not None) == (JobStatus.COMPLETED, True)
    assert job.counters.get("worker.companies_seeded") == 1


def test_run_until_idle_excecao_comum_vira_unexpected(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    stub = FakeStepHandler(Step.REGISTRY)
    stub.set_error(ValueError("falha com a@b.example"))
    handlers[Step.REGISTRY] = stub
    assert run(run_until_idle(deps, handlers)) == 1
    (item,) = _items(run, db_session, job_id)
    assert (item.status, item.error_code) == (JobItemStatus.FAILED, "UNEXPECTED")
    assert _get_job(run, db_session, job_id).status == JobStatus.COMPLETED_WITH_ERRORS


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (RetryableError("x", error_code="PROVIDER_TEMPORARY"), "PROVIDER_TEMPORARY"),
        (PermanentError("x", error_code="DOMAIN_X"), "DOMAIN_X"),
    ],
)
def test_run_until_idle_app_error_vira_failed_com_o_codigo_sem_retry(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
    error: Exception,
    code: str,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    stub = FakeStepHandler(Step.REGISTRY)
    stub.set_error(error)
    handlers[Step.REGISTRY] = stub
    assert run(run_until_idle(deps, handlers)) == 1
    (item,) = _items(run, db_session, job_id)
    assert (item.status, item.error_code) == (JobItemStatus.FAILED, code)
    assert len(stub.calls) == 1


def test_run_until_idle_etapa_sem_handler_vira_failed(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    del handlers[Step.REGISTRY]
    assert run(run_until_idle(deps, handlers)) == 1
    (item,) = _items(run, db_session, job_id)
    assert (item.status, item.error_code) == (JobItemStatus.FAILED, "WORKER_HANDLER_NOT_REGISTERED")


# ---------- cancel_job (R30) ----------


def _cancel_setup(
    run: Callable[..., Any], s: AsyncSession, status: JobStatus
) -> tuple[uuid.UUID, uuid.UUID]:
    job_id, companies = _queue(run, s, 1, status)
    run(items_repo.enqueue_items(s, job_id, companies, Step.REGISTRY, now=TEST_NOW))
    run(s.flush())
    return job_id, companies[0]


def test_cancel_job_em_job_running_cancela_itens_pendentes(
    deps: Deps, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    from app.worker.job_state import cancel_job

    job_id, company_id = _cancel_setup(run, db_session, JobStatus.RUNNING)
    assert run(cancel_job(deps, job_id)) is True
    assert _get_job(run, db_session, job_id).status is JobStatus.CANCELLED
    row = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert row.status is JobItemStatus.CANCELLED


def test_cancel_job_em_job_ja_cancelado_devolve_false_e_nao_muda_nada(
    deps: Deps, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    from app.worker.job_state import cancel_job

    job_id, company_id = _cancel_setup(run, db_session, JobStatus.RUNNING)
    assert run(cancel_job(deps, job_id)) is True
    before = _get_job(run, db_session, job_id).finished_at
    assert run(cancel_job(deps, job_id)) is False
    assert _get_job(run, db_session, job_id).finished_at == before
    assert _item(run, db_session, job_id, company_id, Step.REGISTRY).status is (
        JobItemStatus.CANCELLED
    )


def test_cancel_job_em_job_inexistente_devolve_false(deps: Deps, run: Callable[..., Any]) -> None:
    from app.worker.job_state import cancel_job

    assert run(cancel_job(deps, uuid.uuid4())) is False


# ---------- revisão final: supressão atômica e redação que falha fechada (R17) ----------

_SITE_EMAIL = "joao.silva@exemplo.com.br"


def _committed_domain(committed_session_factory: Any, run: Callable[..., Any]) -> uuid.UUID:
    async def _go() -> uuid.UUID:
        async with committed_session_factory() as s:
            did = (await domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
            await s.commit()
            return cast(uuid.UUID, did)

    return cast(uuid.UUID, run(_go()))


def _site_contact(did: uuid.UUID, value: str = _SITE_EMAIL, **kw: Any) -> ContactUpsert:
    return _contact(normalized_value=value, origin=ContactOrigin.SITE, domain_id=did, **kw)


async def _count_contacts(factory: Any, value: str) -> int:
    async with factory() as s:
        return cast(
            int,
            await s.scalar(
                select(func.count())
                .select_from(ContactRow)
                .where(ContactRow.value_hash == value_hash(value, PEPPER))
            ),
        )


async def _suppress_commit(factory: Any, value: str = _SITE_EMAIL) -> Any:
    async with factory() as s:
        out = await suppression_repo.add_suppression(
            s,
            contact_type=ContactType.EMAIL,
            normalized_value=value,
            reason=SuppressionReason.OPPOSITION,
            pepper=PEPPER,
            now=TEST_NOW,
        )
        await s.commit()
        return out


def test_corrida_contato_gravado_durante_a_supressao_nao_sobrevive(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    did = _committed_domain(committed_session_factory, run)

    async def _go() -> None:
        async with committed_session_factory() as b:
            await contacts_repo.upsert_contact(b, _site_contact(did), pepper=PEPPER, now=TEST_NOW)
            task = asyncio.create_task(_suppress_commit(committed_session_factory))
            await asyncio.sleep(0.5)
            assert not task.done()  # a supressão espera a gravação em curso
            await b.commit()
            await task

    run(_go())
    assert run(_count_contacts(committed_session_factory, _SITE_EMAIL)) == 0


def test_corrida_supressao_em_curso_barra_a_gravacao_do_contato(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    did = _committed_domain(committed_session_factory, run)

    async def _go() -> Any:
        async with committed_session_factory() as a:
            await suppression_repo.add_suppression(
                a,
                contact_type=ContactType.EMAIL,
                normalized_value=_SITE_EMAIL,
                reason=SuppressionReason.OPPOSITION,
                pepper=PEPPER,
                now=TEST_NOW,
            )

            async def _write() -> Any:
                async with committed_session_factory() as b:
                    got = await contacts_repo.upsert_contact(
                        b, _site_contact(did), pepper=PEPPER, now=TEST_NOW
                    )
                    await b.commit()
                    return got

            task = asyncio.create_task(_write())
            await asyncio.sleep(0.5)
            assert not task.done()
            await a.commit()
            return await task

    assert run(_go()) is None
    assert run(_count_contacts(committed_session_factory, _SITE_EMAIL)) == 0


def test_supressao_depois_do_contato_confirmado_apaga_o_contato(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    did = _committed_domain(committed_session_factory, run)

    async def _put() -> None:
        async with committed_session_factory() as s:
            await contacts_repo.upsert_contact(s, _site_contact(did), pepper=PEPPER, now=TEST_NOW)
            await s.commit()

    run(_put())
    assert run(_count_contacts(committed_session_factory, _SITE_EMAIL)) == 1
    out = run(_suppress_commit(committed_session_factory))
    assert out.contacts_deleted == 1
    assert run(_count_contacts(committed_session_factory, _SITE_EMAIL)) == 0


def test_check_concorrente_com_supressao_nao_sobrevive(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    async def _go() -> None:
        async with committed_session_factory() as b:
            await contacts_repo.upsert_contact_check(
                b, _check(normalized_value=_SITE_EMAIL), pepper=PEPPER, now=TEST_NOW
            )
            task = asyncio.create_task(_suppress_commit(committed_session_factory))
            await asyncio.sleep(0.5)
            assert not task.done()
            await b.commit()
            await task

    run(_go())

    async def _n() -> int:
        async with committed_session_factory() as s:
            return cast(
                int,
                await s.scalar(
                    select(func.count())
                    .select_from(ContactCheckRow)
                    .where(ContactCheckRow.value_hash == value_hash(_SITE_EMAIL, PEPPER))
                ),
            )

    assert run(_n()) == 0


def test_supressao_redige_evidencia_da_mesma_empresa_sem_contato_ligado(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    did, first = _site_evidence(run, db_session, f"fale com {_SITE_EMAIL}")
    run(
        evidence_repo.add_evidence(
            db_session,
            _evidence_at(did, None, TEST_NOW, "ou escreva joao.silva [at] exemplo.com.br hoje"),
            now=TEST_NOW,
        )
    )
    _upsert(run, db_session, _site_contact(did, evidence_id=first))
    _upsert(run, db_session, _contact(normalized_value="x@y.example", **_site_ref(did, first)))
    out = _suppress(run, db_session, _SITE_EMAIL)
    # as duas viram `[suprimido]` com o mesmo `content_hash`: a segunda funde na primeira (D9)
    assert (out.evidence_redacted, out.evidence_deleted) == (1, 1)
    rows = run(db_session.execute(select(EvidenceRow).where(EvidenceRow.domain_id == did)))
    assert [r.excerpt for r in rows.scalars().all()] == [REDACTED_TEXT]


REDACTED_TEXT = "[suprimido]"


def _site_ref(did: uuid.UUID, ev: uuid.UUID) -> dict[str, Any]:
    return {"origin": ContactOrigin.SITE, "domain_id": did, "evidence_id": ev}


def test_supressao_falha_fechada_quando_a_redacao_nao_muda_o_trecho(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    did, ev = _site_evidence(run, db_session, "escreva para j o a o . silva @ exemplo.com.br")
    _upsert(run, db_session, _site_contact(did, evidence_id=ev))
    _upsert(run, db_session, _contact(normalized_value="x@y.example", **_site_ref(did, ev)))
    out = _suppress(run, db_session, _SITE_EMAIL)
    assert out.evidence_redacted == 1
    row = _evidence_row(run, db_session, ev)
    assert row is not None
    assert row.excerpt == REDACTED_TEXT


def test_supressoes_concorrentes_na_mesma_evidencia_nao_perdem_atualizacao(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    e1, e2 = "vendas@exemplo.com.br", "compras@exemplo.com.br"

    async def _setup() -> uuid.UUID:
        async with committed_session_factory() as s:
            did = (await domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
            ev = await evidence_repo.add_evidence(
                s, _evidence_at(did, None, TEST_NOW, f"{e1} e {e2}"), now=TEST_NOW
            )
            for value in (e1, e2):
                await contacts_repo.upsert_contact(
                    s,
                    _site_contact(did, value, evidence_id=ev),
                    pepper=PEPPER,
                    now=TEST_NOW,
                )
            await s.commit()
            return cast(uuid.UUID, did)

    did = run(_setup())

    async def _go() -> None:
        async with committed_session_factory() as a:
            await suppression_repo.add_suppression(
                a,
                contact_type=ContactType.EMAIL,
                normalized_value=e1,
                reason=SuppressionReason.OPPOSITION,
                pepper=PEPPER,
                now=TEST_NOW,
            )
            task = asyncio.create_task(_suppress_commit(committed_session_factory, e2))
            await asyncio.sleep(0.5)
            await a.commit()
            await task

    run(_go())

    async def _texts() -> list[str]:
        async with committed_session_factory() as s:
            rows = await s.scalars(select(EvidenceRow.excerpt).where(EvidenceRow.domain_id == did))
            return list(rows)

    texts = run(_texts())
    assert not any("vendas" in t or "compras" in t for t in texts)


def test_check_de_valor_suprimido_nao_grava(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    _suppress(run, db_session, _EMAIL)
    assert _put_check(run, db_session, _check(), TEST_NOW) is False
    count = run(db_session.scalar(select(func.count()).select_from(ContactCheckRow)))
    assert count == 0


@pytest.mark.parametrize("key", ["raw", "email", "phone", "body"])
def test_check_recusa_metadata_fora_da_lista(
    db_session: AsyncSession, run: Callable[..., Any], key: str
) -> None:
    data = _check(metadata_minimized={key: "joao@exemplo.com.br"})
    with pytest.raises(ValueError, match="fora da lista") as info:
        _put_check(run, db_session, data, TEST_NOW)
    assert "joao" not in str(info.value)


def test_check_recusa_valor_de_metadata_invalido(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    for bad in ("x" * 65, True, 1.5):
        with pytest.raises(ValueError, match="metadata"):
            _put_check(run, db_session, _check(metadata_minimized={"reason": bad}), TEST_NOW)
    ok = _check(metadata_minimized={"reason": "ok", "http_status": 200, "credits": Decimal("1")})
    assert _put_check(run, db_session, ok, TEST_NOW) is True


# ---------- revisão final, lote B: fila, worker e custo ----------


def _seeded_job(
    run: Callable[..., Any], s: AsyncSession, step: Step = Step.REGISTRY
) -> tuple[uuid.UUID, uuid.UUID]:
    """Job `RUNNING` já semeado, com um item `PENDING` da etapa dada."""
    job_id, (company_id,) = _queue(run, s, 1)
    run(jobs_repo.set_seed_progress(s, job_id, cursor=None, done=True, now=TEST_NOW))
    run(items_repo.enqueue_items(s, job_id, [company_id], step, now=TEST_NOW))
    run(s.flush())
    return job_id, company_id


def test_item_venenoso_com_codigo_invalido_nao_derruba_o_worker(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    stub = FakeStepHandler(Step.REGISTRY)
    stub.set_error(AppError("", error_code="http_404"))
    handlers[Step.REGISTRY] = stub
    assert run(run_until_idle(deps, handlers)) == 1
    (item,) = _items(run, db_session, job_id)
    assert (item.status, item.error_code) == (JobItemStatus.FAILED, "WORKER_INVALID_ERROR_CODE")
    assert _get_job(run, db_session, job_id).status == JobStatus.COMPLETED_WITH_ERRORS
    assert len(stub.calls) == 1


def test_falha_ao_gravar_o_desfecho_marca_o_item_como_failed(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)

    async def quebrada(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("banco caiu")

    monkeypatch.setattr(items_repo, "complete_item", quebrada)
    assert run(run_until_idle(deps, handlers)) == 1
    (item,) = _items(run, db_session, job_id)
    assert (item.status, item.error_code) == (JobItemStatus.FAILED, "UNEXPECTED")


def test_run_worker_sobrevive_a_erro_de_ciclo_e_espera_antes_de_repetir(
    deps: Deps,
    handlers: dict[Step, Any],
    clock: Any,
    run: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    stop = asyncio.Event()
    calls: list[int] = []

    async def ciclo(*args: Any, **kwargs: Any) -> int:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("falha no ciclo")
        stop.set()
        return 0

    monkeypatch.setattr(runner_mod, "run_until_idle", ciclo)
    with caplog.at_level(logging.ERROR):
        run(runner_mod.run_worker(deps, handlers, stop=stop))
    assert len(calls) == 2
    assert clock.slept == [1.0]
    assert any(r.exc_info for r in caplog.records)


def test_run_until_idle_encerra_item_com_posse_vencida_e_tentativas_esgotadas(
    deps: Deps, handlers: dict[Step, Any], db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id = _seeded_job(run, db_session)
    run(
        db_session.execute(
            update(JobItemRow)
            .where(JobItemRow.job_id == job_id)
            .values(
                status=JobItemStatus.RUNNING,
                attempt_count=3,
                locked_until=TEST_NOW - timedelta(seconds=1),
            )
        )
    )
    assert run(run_until_idle(deps, handlers)) == 0
    item = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert (item.status, item.error_code) == (JobItemStatus.FAILED, "WORKER_MAX_ATTEMPTS_EXCEEDED")
    assert _get_job(run, db_session, job_id).status == JobStatus.COMPLETED_WITH_ERRORS


def test_contador_acima_do_teto_do_inteiro_e_recusado(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _running_job(run, db_session)
    with pytest.raises(ValueError, match="invalid counter value"):
        run(jobs_repo.increment_counters(db_session, job_id, {"worker.retries": 2**31}))
    teto = 2**31 - 1
    run(jobs_repo.increment_counters(db_session, job_id, {"worker.retries": teto}))
    run(jobs_repo.increment_counters(db_session, job_id, {"worker.retries": teto}))
    assert _get_job(run, db_session, job_id).counters["worker.retries"] == 2 * teto


def _after_claim(monkeypatch: pytest.MonkeyPatch, action: Callable[[Deps], Any]) -> None:
    """Executa `action` entre o commit da reserva e a chamada do handler."""
    original = runner_mod._claim_one

    async def claim_then_act(d: Deps) -> Any:
        item = await original(d)
        if item is not None:
            await action(d)
        return item

    monkeypatch.setattr(runner_mod, "_claim_one", claim_then_act)


def test_item_reservado_antes_do_cancelamento_nao_chega_ao_handler(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, company_id = _seeded_job(run, db_session)
    stub = FakeStepHandler(Step.REGISTRY)
    handlers[Step.REGISTRY] = stub
    _after_claim(monkeypatch, lambda d: cancel_job(d, job_id))
    run(run_until_idle(deps, handlers))
    assert stub.calls == []
    item = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert (item.status, item.attempt_count) == (JobItemStatus.CANCELLED, 0)


def test_etapa_paga_reservada_antes_da_pausa_nao_chega_ao_handler(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, company_id = _seeded_job(run, db_session, Step.DOMAIN_PAID)
    stub = FakeStepHandler(Step.DOMAIN_PAID)
    handlers[Step.DOMAIN_PAID] = stub

    async def pausa(d: Deps) -> None:
        async with d.session_factory() as s:
            await jobs_repo.set_job_status(s, job_id, JobStatus.PAUSED_BUDGET, now=TEST_NOW)
            await s.commit()

    _after_claim(monkeypatch, pausa)
    run(run_until_idle(deps, handlers))
    assert stub.calls == []
    item = _item(run, db_session, job_id, company_id, Step.DOMAIN_PAID)
    assert (item.status, item.attempt_count) == (JobItemStatus.WAITING_BUDGET, 0)


def test_mark_waiting_budget_em_job_cancelado_cancela_sem_somar_contador(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id = _seeded_job(run, db_session)
    (claimed,) = run(items_repo.claim_items(db_session, now=TEST_NOW, limit=1))
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.CANCELLED, now=TEST_NOW))
    kept = run(
        items_repo.mark_waiting_budget(
            db_session, claimed, now=TEST_NOW, counters={"worker.budget_denied": 1}
        )
    )
    assert kept is True
    assert _item(run, db_session, job_id, company_id, Step.REGISTRY).status is (
        JobItemStatus.CANCELLED
    )
    assert "worker.budget_denied" not in _get_job(run, db_session, job_id).counters


def test_settle_usage_recusa_metadata_fora_da_lista(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id = _running_job(run, db_session)
    usage_id = run(usage_repo.record_usage(db_session, _usage(job_id), now=TEST_NOW))
    with pytest.raises(ValueError, match="fora da lista") as info:
        run(
            usage_repo.settle_usage(
                db_session,
                usage_id,
                units=1,
                actual_cost_usd=Decimal("0.1"),
                metadata_minimized={"email": "joao@exemplo.com.br"},
            )
        )
    assert "joao" not in str(info.value)
    assert _usage_row(run, db_session, usage_id).actual_cost_usd is None


def test_varredura_cancela_item_de_job_cancelado_sem_cancel_job(
    deps: Deps, handlers: dict[Step, Any], db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id = _seeded_job(run, db_session)
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.CANCELLED, now=TEST_NOW))
    run(
        db_session.execute(
            update(JobItemRow)
            .where(JobItemRow.job_id == job_id)
            .values(
                status=JobItemStatus.RUNNING,
                attempt_count=1,
                locked_until=TEST_NOW - timedelta(seconds=1),
            )
        )
    )
    run(run_until_idle(deps, handlers))
    assert _item(run, db_session, job_id, company_id, Step.REGISTRY).status is (
        JobItemStatus.CANCELLED
    )


def test_perda_de_posse_soma_o_contador_worker_lease_lost(
    deps: Deps, handlers: dict[Step, Any], db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    job_id, company_id = _seeded_job(run, db_session)

    class PerdePosse(FakeStepHandler):
        async def handle(self, ctx: Any) -> Any:
            await db_session.execute(
                update(JobItemRow)
                .where(JobItemRow.id == ctx.job_item_id)
                .values(locked_until=TEST_NOW + timedelta(days=1))
            )
            return await super().handle(ctx)

    handlers[Step.REGISTRY] = PerdePosse(Step.REGISTRY)
    run(run_until_idle(deps, handlers))
    assert _get_job(run, db_session, job_id).counters["worker.lease_lost"] == 1
    item = _item(run, db_session, job_id, company_id, Step.REGISTRY)
    assert item.status is JobItemStatus.RUNNING


def test_claim_pula_itens_travados_por_outra_transacao(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory

    async def go() -> tuple[int, int]:
        async with f() as s:
            import_id, _ = await imports_repo.create_import(
                s, kind=ImportKind.COMPANIES, filename="a.csv", sha256=SHA, now=TEST_NOW
            )
            data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("1"))
            job_id, _ = await jobs_repo.create_job(s, data, now=TEST_NOW)
            await jobs_repo.set_job_status(s, job_id, JobStatus.RUNNING, now=TEST_NOW)
            factory = CnpjFactory(21)
            ids = [
                (
                    await companies_repo.upsert_company(
                        s, CompanyUpsert(cnpj=factory.numeric(), import_id=import_id), now=TEST_NOW
                    )
                )[0]
                for _ in range(3)
            ]
            await items_repo.enqueue_items(s, job_id, ids, Step.REGISTRY, now=TEST_NOW)
            await s.commit()
        async with f() as a, f() as b:
            first = await items_repo.claim_items(a, now=TEST_NOW, limit=2)  # sem commit
            await b.execute(text("SET LOCAL lock_timeout = '500ms'"))
            second = await items_repo.claim_items(b, now=TEST_NOW, limit=3)
            await b.commit()
            await a.commit()
        return len(first), len(second)

    assert run(go()) == (2, 1)


def test_semeadura_concorrente_nao_conta_empresas_em_dobro(
    deps: Deps,
    committed_session_factory: Any,
    run: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    f = committed_session_factory
    deps_c = replace(deps, session_factory=f)

    async def setup() -> uuid.UUID:
        async with f() as s:
            import_id, _ = await imports_repo.create_import(
                s, kind=ImportKind.COMPANIES, filename="a.csv", sha256=SHA, now=TEST_NOW
            )
            data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("1"))
            job_id, _ = await jobs_repo.create_job(s, data, now=TEST_NOW)
            await jobs_repo.set_job_status(s, job_id, JobStatus.RUNNING, now=TEST_NOW)
            factory = CnpjFactory(33)
            for _ in range(3):
                await companies_repo.upsert_company(
                    s, CompanyUpsert(cnpj=factory.numeric(), import_id=import_id), now=TEST_NOW
                )
            await s.commit()
            return cast(uuid.UUID, job_id)

    job_id = run(setup())
    barrier = asyncio.Barrier(2)
    original = companies_repo.list_companies_for_seeding

    async def listing(*args: Any, **kwargs: Any) -> Any:
        page = await original(*args, **kwargs)
        # sem a trava do job, os dois chegam aqui antes de qualquer commit
        with contextlib.suppress(TimeoutError, asyncio.BrokenBarrierError):
            await asyncio.wait_for(barrier.wait(), 0.5)
        return page

    monkeypatch.setattr(companies_repo, "list_companies_for_seeding", listing)
    pages: list[int] = []
    original_enqueue = items_repo.enqueue_items

    async def counting_enqueue(*args: Any, **kwargs: Any) -> int:
        created = cast(int, await original_enqueue(*args, **kwargs))
        pages.append(created)
        return created

    monkeypatch.setattr(items_repo, "enqueue_items", counting_enqueue)

    async def both() -> None:
        await asyncio.gather(
            runner_mod._seed_job(deps_c, job_id), runner_mod._seed_job(deps_c, job_id)
        )

    run(both())

    async def read() -> tuple[dict[str, int], int]:
        async with f() as s:
            job = await jobs_repo.get_job(s, job_id)
            assert job is not None
            n = await s.scalar(select(func.count()).select_from(JobItemRow))
            return dict(job.counters), n or 0

    async def cursor() -> str | None:
        async with f() as s:
            return await s.scalar(select(JobRow.seed_cursor).where(JobRow.id == job_id))

    counters, n_items = run(read())
    assert n_items == 3
    assert counters["worker.companies_seeded"] == 3
    # com a trava, a segunda semeadura relê o cursor e não semeia nada: uma só página com empresas
    assert pages == [3]
    gen = CnpjFactory(33)
    ultimo = max(gen.numeric() for _ in range(3))
    assert run(cursor()) == ultimo


# ---------- revisão final 3: supressão substitui o trecho inteiro, travas sem impasse ----------

_ANA = "ana.souza@exemplo.com.br"
_BIA = "bia.lima@exemplo.com.br"
_REDACTED_URL = "about:suprimido"


def _evidence_with_url(did: Any, excerpt: str, url: str = "https://empresa.example/contato") -> Any:
    return replace(
        _evidence_at(did, None, TEST_NOW, excerpt),
        source_url=url,
        kind=EvidenceKind.CONTACT_PUBLISHED,
    )


def _domain_evidence(run: Callable[..., Any], s: AsyncSession, did: Any) -> list[EvidenceRow]:
    rows = run(
        s.execute(
            select(EvidenceRow)
            .where(EvidenceRow.domain_id == did)
            .execution_options(populate_existing=True)
        )
    )
    return list(rows.scalars().all())


def _add_with_url(
    run: Callable[..., Any], s: AsyncSession, did: Any, excerpt: str, url: str | None = None
) -> uuid.UUID:
    data = (
        _evidence_with_url(did, excerpt) if url is None else _evidence_with_url(did, excerpt, url)
    )
    return cast(uuid.UUID, run(evidence_repo.add_evidence(s, data, now=TEST_NOW)))


def _expected_hash(row: EvidenceRow) -> str:
    return hashlib.sha256(
        f"{row.kind.value}\x1f{row.source_url}\x1f{row.excerpt}".encode()
    ).hexdigest()


def test_a1_mailto_com_nul_codificado_nao_derruba_a_supressao(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    s = db_session
    did = run(domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
    e1 = _add_with_url(run, s, did, f"fale: {_ANA}")
    e2 = _add_with_url(run, s, did, f"mailto:ana.souza%40exemplo.com.br?body=%00 ou {_BIA}")
    _upsert(run, s, _site_contact(did, _ANA, evidence_id=e1))
    bia = _upsert(run, s, _site_contact(did, _BIA, evidence_id=e2))
    out = _suppress(run, s, _ANA)
    assert out.created
    assert out.contacts_deleted == 1
    assert _contact_row(run, s, bia).evidence_id == e2
    for row in _domain_evidence(run, s, did):
        assert "\x00" not in row.excerpt + row.source_url
        assert "\x1f" not in row.excerpt + row.source_url
        assert "ana.souza" not in row.excerpt.lower()
    row2 = _evidence_row(run, s, e2)
    assert row2 is not None
    assert row2.excerpt == REDACTED_TEXT
    assert row2.content_hash == _expected_hash(row2)


@pytest.mark.parametrize(
    "url",
    [
        "https://x.example/contato?email=ana.souza@exemplo.com.br",
        "mailto:ana.souza@exemplo.com.br",
        "mailto:ana.souza%40exemplo.com.br?subject=oi",
        "https://x.example/c?e=ana.souza%2540exemplo.com.br",
    ],
)
def test_a5_valor_na_source_url_troca_url_e_trecho(
    db_session: AsyncSession, run: Callable[..., Any], url: str
) -> None:
    s = db_session
    did = run(domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
    linked = _add_with_url(run, s, did, f"fale: {_ANA} ou {_BIA}", url)
    _add_with_url(run, s, did, "sem contato aqui", url + "&x=1")
    _upsert(run, s, _site_contact(did, _ANA, evidence_id=linked))
    _upsert(run, s, _site_contact(did, _BIA, evidence_id=linked))
    out = _suppress(run, s, _ANA)
    assert out.evidence_redacted + out.evidence_deleted == 2
    rows = _domain_evidence(run, s, did)
    assert {(r.source_url, r.excerpt) for r in rows} == {(_REDACTED_URL, REDACTED_TEXT)}
    assert all(r.content_hash == _expected_hash(r) for r in rows)
    assert len(rows) == 1  # as duas ficam idênticas e se fundem (D9)


def test_a6_html_codificado_com_valor_vira_so_suprimido(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    s = db_session
    did = run(domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
    ev = _add_with_url(
        run, s, did, "&lt;script&gt;alert(1)&lt;/script&gt; ana.souza&#64;exemplo.com.br"
    )
    _upsert(run, s, _site_contact(did, _ANA, evidence_id=ev))
    _upsert(run, s, _site_contact(did, _BIA, evidence_id=ev))
    _suppress(run, s, _ANA)
    row = _evidence_row(run, s, ev)
    assert row is not None
    assert row.excerpt == REDACTED_TEXT


def test_b2_evidencia_de_outro_valor_parecido_fica_intacta(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    """Detecção larga (revisão final 4, N3): o valor como substring é trocado; o resto, não."""
    s = db_session
    did = run(domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
    mine = _add_with_url(run, s, did, "fale com ana@x.com", "https://x.example/a")
    superset = [
        _add_with_url(run, s, did, "fale com mariana@x.com", "https://x.example/b"),
        _add_with_url(run, s, did, "fale com ana@x.com.br", "https://x.example/c"),
    ]
    similar = [
        _add_with_url(run, s, did, "CEP 01198-765 nº 4321", "https://x.example/d"),
        _add_with_url(run, s, did, "fale com bia@x.com", "https://x.example/e"),
        _add_with_url(run, s, did, "fale com ana@y.com", "https://x.example/f"),
    ]
    before = {
        i: (r.excerpt, r.source_url, r.content_hash)
        for i in similar
        if (r := _evidence_row(run, s, i))
    }
    _upsert(run, s, _site_contact(did, "ana@x.com", evidence_id=mine))
    _upsert(run, s, _site_contact(did, _BIA, evidence_id=mine))
    _suppress(run, s, "ana@x.com")
    for i in similar:
        r = _evidence_row(run, s, i)
        assert r is not None
        assert (r.excerpt, r.source_url, r.content_hash) == before[i]
    for i in (mine, *superset):
        row = _evidence_row(run, s, i)
        assert row is None or row.excerpt == REDACTED_TEXT  # fundida na primeira (D9) ou trocada
    assert not [r for r in _domain_evidence(run, s, did) if "ana@x.com" in r.excerpt]


def test_b2_telefone_nao_casa_cep(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    s = db_session
    did = run(domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
    cep = _add_with_url(run, s, did, "CEP 01198-765 nº 4321", "https://x.example/d")
    _suppress(run, s, "+5511987654321", ContactType.PHONE)
    row = _evidence_row(run, s, cep)
    assert row is not None
    assert row.excerpt == "CEP 01198-765 nº 4321"


def test_a4_upsert_de_valor_suprimido_devolve_none_sem_tocar_a_evidencia(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    # revisão final 4: `upsert_contact` não escreve evidência; a reentrada do valor em evidência
    # é contrato da T4 (consultar a supressão antes de `add_evidence`)
    s = db_session
    did = run(domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
    _suppress(run, s, _ANA)
    ev = _add_with_url(run, s, did, f"recrawl: {_ANA}", f"mailto:{_ANA}")
    before = _evidence_row(run, s, ev)
    assert before is not None
    snapshot = (before.excerpt, before.source_url, before.content_hash)
    assert _upsert(run, s, _site_contact(did, _ANA, evidence_id=ev)) is None
    row = _evidence_row(run, s, ev)
    assert row is not None
    assert (row.excerpt, row.source_url, row.content_hash) == snapshot


def test_a3_c1_escritor_com_evidencia_e_supressao_nao_se_travam(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory

    async def _setup() -> tuple[uuid.UUID, uuid.UUID]:
        async with f() as s:
            did = (await domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
            ea = await evidence_repo.add_evidence(
                s, _evidence_with_url(did, f"antigo: {_ANA}"), now=TEST_NOW
            )
            eb = await evidence_repo.add_evidence(
                s, _evidence_with_url(did, f"fale: {_BIA}", "https://x.example/b"), now=TEST_NOW
            )
            await contacts_repo.upsert_contact(
                s, _site_contact(did, _ANA, evidence_id=ea), pepper=PEPPER, now=TEST_NOW
            )
            await s.commit()
            return did, eb

    did, eb = run(_setup())

    async def writer() -> str:
        async with f() as s:
            await contacts_repo.upsert_contact(
                s, _site_contact(did, _BIA, evidence_id=eb), pepper=PEPPER, now=TEST_NOW
            )
            await asyncio.sleep(0.6)
            await contacts_repo.upsert_contact(
                s, _site_contact(did, _ANA, evidence_id=eb), pepper=PEPPER, now=TEST_NOW
            )
            await s.commit()
            return "writer"

    async def suppressor() -> str:
        await asyncio.sleep(0.2)
        await _suppress_commit(f, _ANA)
        return "suppressor"

    async def _go() -> list[Any]:
        return await asyncio.gather(writer(), suppressor(), return_exceptions=True)

    assert run(_go()) == ["writer", "suppressor"]
    assert run(_count_contacts(f, _ANA)) == 0
    assert run(_count_contacts(f, _BIA)) == 1


def test_a3_c2_escritores_em_ordem_inversa_nao_se_travam(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory
    x, y = "contador@exemplo.com.br", "fiscal@exemplo.com.br"

    async def _domain(name: str) -> uuid.UUID:
        async with f() as s:
            did = (await domains_repo.get_or_create_domain(s, name)).id
            await s.commit()
            return cast(uuid.UUID, did)

    d1, d2 = run(_domain("um.example.com.br")), run(_domain("dois.example.com.br"))

    async def writer(did: uuid.UUID, first: str, second: str) -> str:
        async with f() as s:
            await contacts_repo.upsert_contact(
                s, _site_contact(did, first), pepper=PEPPER, now=TEST_NOW
            )
            await asyncio.sleep(0.4)
            await contacts_repo.upsert_contact(
                s, _site_contact(did, second), pepper=PEPPER, now=TEST_NOW
            )
            await s.commit()
            return "ok"

    async def _go() -> list[Any]:
        return await asyncio.gather(writer(d1, x, y), writer(d2, y, x), return_exceptions=True)

    assert run(_go()) == ["ok", "ok"]
    assert run(_count_contacts(f, x)) == 2
    assert run(_count_contacts(f, y)) == 2


# ---------- revisão final 3, lote D: fila sem impasse e worker resiliente ----------


def _concurrent_job(
    f: Any, run: Callable[..., Any], items: int, *, status: JobStatus = JobStatus.RUNNING
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    async def _setup() -> tuple[uuid.UUID, list[uuid.UUID]]:
        async with f() as s:
            import_id, _ = await imports_repo.create_import(
                s, kind=ImportKind.COMPANIES, filename="a.csv", sha256=SHA, now=TEST_NOW
            )
            data = JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("10"))
            job_id, _ = await jobs_repo.create_job(s, data, now=TEST_NOW)
            await jobs_repo.set_job_status(s, job_id, status, now=TEST_NOW)
            factory = CnpjFactory(77)
            ids = [
                (
                    await companies_repo.upsert_company(
                        s, CompanyUpsert(cnpj=factory.numeric(), import_id=import_id), now=TEST_NOW
                    )
                )[0]
                for _ in range(items)
            ]
            await items_repo.enqueue_items(s, job_id, ids, Step.REGISTRY, now=TEST_NOW)
            await s.commit()
            return cast(uuid.UUID, job_id), ids

    return run(_setup())


def test_d1_dois_complete_item_com_contadores_no_mesmo_job_nao_se_travam(
    committed_session_factory: Any, run: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    f = committed_session_factory
    original = items_repo._lock_job_status

    async def lock_then_wait(session: AsyncSession, job_id: uuid.UUID) -> Any:
        status = await original(session, job_id)
        await asyncio.sleep(0.15)  # força: cada um já tomou a trava antes do UPDATE do outro
        return status

    monkeypatch.setattr(items_repo, "_lock_job_status", lock_then_wait)
    rounds = 8
    for _ in range(rounds):
        job_id, _ids = _concurrent_job(f, run, 2)

        async def _claim(job_id: uuid.UUID = job_id) -> list[Any]:
            async with f() as s:
                claimed = await items_repo.claim_items(s, now=TEST_NOW, limit=2, job_id=job_id)
                await s.commit()
                return claimed

        claimed = run(_claim())
        assert len(claimed) == 2

        async def _finish(item: Any) -> str:
            async with f() as s:
                await items_repo.complete_item(
                    s,
                    item,
                    status=JobItemStatus.DONE,
                    now=TEST_NOW,
                    counters={"worker.companies_seeded": 1},
                )
                await s.commit()
                return "ok"

        async def _both(claimed: list[Any] = claimed) -> list[Any]:
            return await asyncio.gather(*(_finish(i) for i in claimed), return_exceptions=True)

        assert run(_both()) == ["ok", "ok"]

        async def _read(job_id: uuid.UUID = job_id) -> int:
            async with f() as s:
                job = await jobs_repo.get_job(s, job_id)
                assert job is not None
                return job.counters["worker.companies_seeded"]

        assert run(_read()) == 2


def _so_registry() -> FakeStepHandler:
    """Handler que conclui a etapa inicial sem criar a seguinte."""
    return FakeStepHandler(
        Step.REGISTRY, result=StepResult(outcome=StepOutcome.DONE, next_step=None)
    )


class _ContaItens(FakeStepHandler):
    async def handle(self, ctx: Any) -> StepResult:
        await asyncio.sleep(0.005)
        return StepResult(outcome=StepOutcome.DONE, counters={"worker.companies_seeded": 1})


def test_d1_dois_workers_no_mesmo_job_terminam_todos_os_itens_done(
    deps: Deps, committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory
    deps_c = replace(deps, session_factory=f)
    job_id, _ids = _concurrent_job(f, run, 30, status=JobStatus.QUEUED)
    handlers = {Step.REGISTRY: _ContaItens(Step.REGISTRY)}

    async def _both() -> list[Any]:
        return await asyncio.gather(
            run_until_idle(deps_c, handlers),
            run_until_idle(deps_c, handlers),
            return_exceptions=True,
        )

    results = run(_both())
    assert all(isinstance(r, int) for r in results)
    assert sum(results) == 30

    async def _read() -> tuple[list[tuple[Any, Any]], dict[str, int]]:
        async with f() as s:
            rows = (
                await s.execute(
                    select(JobItemRow.status, JobItemRow.error_code).where(
                        JobItemRow.job_id == job_id
                    )
                )
            ).all()
            job = await jobs_repo.get_job(s, job_id)
            assert job is not None
            return [tuple(r) for r in rows], dict(job.counters)

    rows, counters = run(_read())
    assert rows == [(JobItemStatus.DONE, None)] * 30
    assert counters["worker.companies_seeded"] == 30


class _FakePgError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


@pytest.mark.parametrize("sqlstate", ["40P01", "40001"])
def test_d1_desfecho_repete_em_transacao_nova_apos_impasse(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
    sqlstate: str,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    handlers[Step.REGISTRY] = _so_registry()
    original = runner_mod._write_outcome
    calls: list[int] = []

    async def flaky(*args: Any, **kwargs: Any) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise DBAPIError("UPDATE jobs", {}, _FakePgError(sqlstate))
        await original(*args, **kwargs)

    monkeypatch.setattr(runner_mod, "_write_outcome", flaky)
    assert run(run_until_idle(deps, handlers)) == 1
    (item,) = _items(run, db_session, job_id)
    assert (item.status, item.error_code) == (JobItemStatus.DONE, None)
    assert len(calls) == 2


def test_d1_desfecho_desiste_depois_de_tres_impasses(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    handlers[Step.REGISTRY] = _so_registry()
    calls: list[int] = []

    async def always(*args: Any, **kwargs: Any) -> None:
        calls.append(1)
        raise DBAPIError("UPDATE jobs", {}, _FakePgError("40P01"))

    monkeypatch.setattr(runner_mod, "_write_outcome", always)
    assert run(run_until_idle(deps, handlers)) == 1
    (item,) = _items(run, db_session, job_id)
    assert (item.status, item.error_code) == (JobItemStatus.FAILED, "UNEXPECTED")
    assert len(calls) == 3


def test_d1_erro_comum_no_desfecho_nao_repete(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    handlers[Step.REGISTRY] = _so_registry()
    calls: list[int] = []

    async def broken(*args: Any, **kwargs: Any) -> None:
        calls.append(1)
        raise DBAPIError("UPDATE jobs", {}, _FakePgError("23505"))

    monkeypatch.setattr(runner_mod, "_write_outcome", broken)
    run(run_until_idle(deps, handlers))
    assert len(calls) == 1
    (item,) = _items(run, db_session, job_id)
    assert item.status is JobItemStatus.FAILED


def test_b3_options_invalidas_num_job_nao_travam_a_fila_dos_outros(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    ruim, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    bom, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    run(db_session.execute(update(JobRow).where(JobRow.id == ruim).values(options={"bogus": 1})))
    stub = _so_registry()
    handlers[Step.REGISTRY] = stub
    run(run_until_idle(deps, handlers))
    itens_ruins = _items(run, db_session, ruim)
    assert itens_ruins
    assert {(i.status, i.error_code, i.locked_until) for i in itens_ruins} == {
        (JobItemStatus.FAILED, "UNEXPECTED", None)
    }
    itens_bons = _items(run, db_session, bom)
    assert itens_bons
    assert {i.status for i in itens_bons} == {JobItemStatus.DONE}
    assert len(stub.calls) == len(itens_bons)
    assert _get_job(run, db_session, ruim).status is JobStatus.COMPLETED_WITH_ERRORS
    assert _get_job(run, db_session, bom).status is JobStatus.COMPLETED


def test_b5_cancelled_error_do_handler_vira_falha_do_item(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 2)
    stub = FakeStepHandler(Step.REGISTRY)
    stub.set_error(asyncio.CancelledError())
    handlers[Step.REGISTRY] = stub
    assert run(run_until_idle(deps, handlers)) == 2
    rows = _items(run, db_session, job_id)
    assert {(i.status, i.error_code) for i in rows} == {(JobItemStatus.FAILED, "UNEXPECTED")}
    assert _get_job(run, db_session, job_id).status is JobStatus.COMPLETED_WITH_ERRORS


def test_b5_cancelamento_do_worker_devolve_o_item_e_propaga(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    started = asyncio.Event()

    class Parado(FakeStepHandler):
        async def handle(self, ctx: Any) -> StepResult:
            started.set()
            await asyncio.Event().wait()
            raise AssertionError("inalcançável")

    handlers[Step.REGISTRY] = Parado(Step.REGISTRY)

    async def go() -> bool:
        task = asyncio.ensure_future(run_until_idle(deps, handlers))
        await started.wait()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            return True
        return False

    assert run(go()) is True
    (item,) = _items(run, db_session, job_id)
    # o handler já tinha começado: a tentativa não é devolvida (revisão final 4, N7)
    assert (item.status, item.attempt_count, item.locked_until) == (JobItemStatus.PENDING, 1, None)


def test_budget_exceeded_com_job_cancelado_no_meio_nao_estaciona_itens_pagos(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, ids = _worker_job(run, db_session, cnpj_factory, 2)
    run(jobs_repo.set_job_status(db_session, job_id, JobStatus.RUNNING, now=TEST_NOW))
    run(jobs_repo.set_seed_progress(db_session, job_id, cursor=None, done=True, now=TEST_NOW))
    run(items_repo.enqueue_items(db_session, job_id, ids, Step.DOMAIN_PAID, now=TEST_NOW))
    run(db_session.flush())

    class Cancela(FakeStepHandler):
        async def handle(self, ctx: Any) -> StepResult:
            # cancelamento confirmado sem varrer os itens, logo antes do desfecho
            async with deps.session_factory() as s:
                await jobs_repo.set_job_status(s, job_id, JobStatus.CANCELLED, now=TEST_NOW)
                await s.commit()
            raise BudgetExceededError()

    handlers[Step.DOMAIN_PAID] = Cancela(Step.DOMAIN_PAID)
    assert run(run_until_idle(deps, handlers)) == 1
    statuses = sorted(i.status.value for i in _items(run, db_session, job_id))
    assert statuses == ["CANCELLED", "CANCELLED"]


# ---------- revisão final 4: upsert sem escrita de evidência, custo limitado ----------


def test_n1_upsert_suprimido_nao_apaga_a_evidencia_que_o_proximo_contato_usa(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    s = db_session
    did = run(domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
    _suppress(run, s, _ANA)
    page = f"Fale: {_ANA} / {_BIA}"
    ev = _add_with_url(run, s, did, page)
    assert _upsert(run, s, _site_contact(did, _ANA, evidence_id=ev)) is None
    row = _evidence_row(run, s, ev)
    assert row is not None
    assert row.excerpt == page  # nada foi escrito: a FK do contato seguinte continua válida
    bia = _upsert(run, s, _site_contact(did, _BIA, evidence_id=ev))
    assert bia is not None
    assert _contact_row(run, s, bia).evidence_id == ev


def test_n6_upsert_suprimido_nao_mexe_em_evidencia_de_outro_dominio(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    s = db_session
    d1 = run(domains_repo.get_or_create_domain(s, "um.example.com.br")).id
    d2 = run(domains_repo.get_or_create_domain(s, "dois.example.com.br")).id
    alheia = _add_with_url(run, s, d2, "CNPJ 11.222.333/0001-81 Razão Social X Ltda")
    before = _evidence_row(run, s, alheia)
    assert before is not None
    snapshot = (before.excerpt, before.source_url, before.content_hash)
    _suppress(run, s, _ANA)
    assert _upsert(run, s, _site_contact(d1, _ANA, evidence_id=alheia)) is None
    row = _evidence_row(run, s, alheia)
    assert row is not None
    assert (row.excerpt, row.source_url, row.content_hash) == snapshot


def test_n2_upsert_suprimido_nao_segura_a_evidencia_que_outra_supressao_precisa(
    committed_session_factory: Any, run: Callable[..., Any]
) -> None:
    f = committed_session_factory
    page = f"Fale: {_ANA} / {_BIA}"

    async def _setup() -> tuple[uuid.UUID, uuid.UUID]:
        async with f() as s:
            did = (await domains_repo.get_or_create_domain(s, "exemplo.com.br")).id
            ev = await evidence_repo.add_evidence(s, _evidence_with_url(did, page), now=TEST_NOW)
            await contacts_repo.upsert_contact(
                s, _site_contact(did, _BIA, evidence_id=ev), pepper=PEPPER, now=TEST_NOW
            )
            await s.commit()
        await _suppress_commit(f, _ANA)
        return did, ev

    did, ev = run(_setup())
    order: list[str] = []

    async def crawler() -> None:
        async with f() as s:
            await contacts_repo.upsert_contact(
                s, _site_contact(did, _ANA, evidence_id=ev), pepper=PEPPER, now=TEST_NOW
            )
            await asyncio.sleep(0.8)  # a transação do crawler segue aberta
            order.append("crawler")
            await s.commit()

    async def suppressor() -> None:
        await asyncio.sleep(0.2)
        await _suppress_commit(f, _BIA)
        order.append("supressao")

    async def _go() -> list[Any]:
        return await asyncio.gather(crawler(), suppressor(), return_exceptions=True)

    assert run(_go()) == [None, None]
    assert order == ["supressao", "crawler"]  # a supressão não esperou o crawler


def test_n4_add_evidence_recusa_source_url_acima_de_2048(run: Callable[..., Any]) -> None:
    session: Any = None  # a recusa vem antes de qualquer SQL
    data = replace(
        _evidence_at(uuid.uuid4(), None, TEST_NOW), source_url="https://x.example/" + "a" * 2031
    )
    assert len(data.source_url) == 2049
    with pytest.raises(ValueError, match="source_url acima de 2048") as exc:
        run(evidence_repo.add_evidence(session, data, now=TEST_NOW))
    assert "aaaa" not in str(exc.value)


def test_n4_add_evidence_aceita_source_url_de_2048(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    did = run(domains_repo.get_or_create_domain(db_session, "exemplo.com.br")).id
    url = "https://x.example/" + "a" * 2030
    assert len(url) == 2048
    assert _add_with_url(run, db_session, did, "trecho", url)


def test_n7_cancelamentos_no_meio_do_handler_esgotam_as_tentativas(
    deps: Deps,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    job_id, _, _ = _worker_job(run, db_session, cnpj_factory, 1)
    started = asyncio.Event()

    class Parado(FakeStepHandler):
        async def handle(self, ctx: Any) -> StepResult:
            started.set()
            await asyncio.Event().wait()
            raise AssertionError("inalcançável")

    handlers[Step.REGISTRY] = Parado(Step.REGISTRY)

    async def cycle() -> bool:
        started.clear()
        task = asyncio.ensure_future(run_until_idle(deps, handlers))
        waiter = asyncio.ensure_future(started.wait())
        await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
        waiter.cancel()
        if task.done():
            await task
            return False
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return True

    seen = []
    for _ in range(4):
        cancelled = run(cycle())
        (item,) = _items(run, db_session, job_id)
        seen.append((cancelled, item.status, item.attempt_count, item.error_code))
    assert seen == [
        (True, JobItemStatus.PENDING, 1, None),
        (True, JobItemStatus.PENDING, 2, None),
        (True, JobItemStatus.FAILED, 3, "WORKER_MAX_ATTEMPTS_EXCEEDED"),
        (False, JobItemStatus.FAILED, 3, "WORKER_MAX_ATTEMPTS_EXCEEDED"),
    ]


def test_n8_options_invalidas_falham_o_job_inteiro_numa_chamada(
    db_session: AsyncSession, run: Callable[..., Any], cnpj_factory: CnpjFactory
) -> None:
    s = db_session
    ruim, import_id, _ = _worker_job(run, s, cnpj_factory, 0)
    rows = [_up(import_id, cnpj_factory.numeric()) for _ in range(1500)]
    for chunk in (rows[:750], rows[750:]):
        run(companies_repo.bulk_upsert_companies(s, chunk, now=TEST_NOW))
    ids = list(run(s.scalars(select(CompanyRow.id).where(CompanyRow.import_id == import_id))))
    bom, _, bom_ids = _worker_job(run, s, cnpj_factory, 1)
    for job_id, company_ids in ((ruim, ids), (bom, bom_ids)):
        run(jobs_repo.set_job_status(s, job_id, JobStatus.RUNNING, now=TEST_NOW))
        run(items_repo.enqueue_items(s, job_id, company_ids, Step.REGISTRY, now=TEST_NOW))
    run(s.execute(update(JobRow).where(JobRow.id == ruim).values(options={"bogus": 1})))
    run(s.flush())
    t0 = time.perf_counter()
    claimed = run(items_repo.claim_items(s, now=TEST_NOW, limit=1))
    assert time.perf_counter() - t0 < 1.0
    assert [c.job_id for c in claimed] == [bom]
    rows_ruins = _items(run, s, ruim)
    assert len(rows_ruins) == 1500
    assert {(i.status, i.error_code) for i in rows_ruins} == {(JobItemStatus.FAILED, "UNEXPECTED")}
    assert _get_job(run, s, ruim).counters.get("worker.job_errors") == 1


def test_r5_telefone_com_separador_espacado_em_evidencia_nao_ligada_e_redigido(
    db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    did, e1 = _site_evidence(run, db_session, "Fale conosco: (11) 98765-4321")
    e2 = run(
        evidence_repo.add_evidence(
            db_session,
            _evidence_at(did, None, TEST_NOW, "Rodapé - Fone: (11) 98765 - 4321 | Seg a Sex"),
            now=TEST_NOW,
        )
    )
    site = {"origin": ContactOrigin.SITE, "domain_id": did, "evidence_id": e1}
    phone = "+5511987654321"
    _upsert(run, db_session, _contact(type=ContactType.PHONE, normalized_value=phone, **site))
    _suppress(run, db_session, phone, ContactType.PHONE)
    ligada = _evidence_row(run, db_session, e1)  # pode ser apagada: era só deste contato
    assert ligada is None or "98765" not in ligada.excerpt
    row = _evidence_row(run, db_session, e2)
    assert row is not None
    assert row.excerpt == "[suprimido]"


def test_r5_options_invalidas_com_workers_concorrentes_sem_impasse(
    deps: Deps,
    committed_session_factory: Any,
    run: Callable[..., Any],
    cnpj_factory: CnpjFactory,
) -> None:
    f = committed_session_factory

    async def seed() -> tuple[uuid.UUID, uuid.UUID]:
        async with f() as s:
            ids: list[uuid.UUID] = []
            for n in (300, 5):
                import_id, _ = await imports_repo.create_import(
                    s,
                    kind=ImportKind.COMPANIES,
                    filename=f"r5-{n}.csv",
                    sha256=uuid.uuid4().hex * 2,
                    now=TEST_NOW,
                )
                data = JobCreate(
                    import_id=import_id, options=JobOptions(), budget_usd=Decimal("10")
                )
                for _ in range(n):
                    await companies_repo.upsert_company(
                        s, _up(import_id, cnpj_factory.numeric()), now=TEST_NOW
                    )
                job_id, _ = await jobs_repo.create_job(s, data, now=TEST_NOW)
                ids.append(job_id)
            await s.execute(update(JobRow).where(JobRow.id == ids[0]).values(options={"bogus": 1}))
            await s.commit()
        return ids[0], ids[1]

    ruim, bom = run(seed())
    stub = _so_registry()
    concurrent = replace(deps, session_factory=f)
    results = run(
        asyncio.gather(
            *(run_until_idle(concurrent, {Step.REGISTRY: stub}) for _ in range(4)),
            return_exceptions=True,
        )
    )
    assert [r for r in results if isinstance(r, BaseException)] == []

    async def status(job_id: uuid.UUID) -> JobStatus:
        async with f() as s:
            job = await jobs_repo.get_job(s, job_id)
            assert job is not None
            return cast(JobStatus, job.status)

    assert run(status(bom)) is JobStatus.COMPLETED
    assert run(status(ruim)) is JobStatus.COMPLETED_WITH_ERRORS
