"""Testes [db] dos repositórios que vão além dos cenários (spec 00 §5.7); síncronos, com `run`."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.constants import REJECTED_REPORT_MAX_ENTRIES
from app.domain.enums import (
    CompanyDomainState,
    DnsStatus,
    Eligibility,
    EmailDomainKind,
    ImportKind,
    ImportStatus,
    MxStatus,
    RegistryStatus,
)
from app.repositories import companies as companies_repo
from app.repositories import domains as domains_repo
from app.repositories import imports as imports_repo
from app.repositories import registry as registry_repo
from app.repositories.models import CompanyRow, DomainRow, ImportRow
from app.repositories.types import CompanyUpsert, RegistryRecordUpsert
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
