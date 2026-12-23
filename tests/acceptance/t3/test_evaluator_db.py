"""Avaliador I: descartes, blocklist, leitura e página ilegível (spec 03, R3, R5, R12, R25, R29).

Plano T3-35; testes `[db]` com `run`, `db_session`, `make_company`, `evaluator`, `fakes` e
`log_lines`. Vínculo de decisão humana é criado direto pelo modelo ORM (só para preparar o banco).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import cnpj_is_head
from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    EmailDomainKind,
    EvidenceKind,
    FetchStatus,
    RegistryStatus,
    SharedReason,
)
from app.repositories import company_domains as links_repo
from app.repositories import domains as domains_repo
from app.repositories import evidence as evidence_repo
from app.repositories import registry as registry_repo
from app.repositories.models import CompanyDomainRow, CompanyRow, DomainRow
from app.repositories.types import LinkDecision, LinkProposal, RegistryRecordUpsert
from app.services.domain_discovery.candidates import Candidate
from app.services.domain_discovery.constants import RULE_VERSION
from app.services.domain_discovery.evaluator import CandidateEvaluator, EvaluationOutcome
from tests.conftest import TEST_NOW, Fakes
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t3.banco import all_text, domain_row, evidence_of_link, links_of
from tests.fixtures.t3.sites import SITES_DIR, register_site

Run = Callable[..., Any]
MakeCompany = Callable[..., CompanyRow]
COMPANY_NAME = "Exemplo Ltda"


def _candidate(
    fqdn: str,
    source: DomainSource = DomainSource.INFORMED,
    kind: DomainLinkKind = DomainLinkKind.WEBSITE,
) -> Candidate:
    return Candidate(fqdn=fqdn, source=source, kind=kind)


async def _all_links(session: AsyncSession, company_id: uuid.UUID) -> list[CompanyDomainRow]:
    await session.flush()
    stmt = (
        select(CompanyDomainRow)
        .where(CompanyDomainRow.company_id == company_id)
        .execution_options(populate_existing=True)
    )
    return list((await session.execute(stmt)).scalars().all())


async def _domain_rows(session: AsyncSession, fqdn: str) -> list[DomainRow]:
    await session.flush()
    stmt = select(DomainRow).where(DomainRow.fqdn == fqdn).execution_options(populate_existing=True)
    return list((await session.execute(stmt)).scalars().all())


def _events(log_lines: list[str], name: str) -> list[dict[str, Any]]:
    parsed = [json.loads(line) for line in log_lines]
    return [item for item in parsed if item.get("event") == name]


@pytest.fixture
def company(make_company: MakeCompany) -> CompanyRow:
    return make_company(name=COMPANY_NAME)


# ---------------------------------------------------------------- R3: provedor gratuito


def test_free_email_domain_is_discarded_without_any_write(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    candidate = _candidate(
        "correio-gratis.example", DomainSource.IMPORT_EMAIL, DomainLinkKind.EMAIL
    )

    result = run(evaluator.evaluate(company, candidate))

    assert result.outcome is EvaluationOutcome.DISCARDED
    assert run(_all_links(db_session, company.id)) == []
    assert run(_domain_rows(db_session, "correio-gratis.example")) == []
    assert fakes.fetcher.calls == []


# ---------------------------------------------------------------- R5: decisão humana


def test_link_rejected_by_human_is_discarded_without_reading(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    domain = run(domains_repo.get_or_create_domain(db_session, "humano.example"))
    db_session.add(
        CompanyDomainRow(
            id=uuid.uuid4(),
            company_id=company.id,
            domain_id=domain.id,
            kind=DomainLinkKind.WEBSITE,
            status=DomainLinkStatus.REJECTED,
            source=DomainSource.INFORMED,
            decided_by=DecidedBy.HUMAN,
            inherited=False,
            reasons=["OPERADOR_DESCARTOU"],
            created_at=TEST_NOW,
            updated_at=TEST_NOW,
        )
    )
    run(db_session.flush())

    result = run(evaluator.evaluate(company, _candidate("humano.example")))

    assert result.outcome is EvaluationOutcome.DISCARDED
    assert fakes.fetcher.calls == []
    links = run(_all_links(db_session, company.id))
    assert [(link.status, link.decided_by) for link in links] == [
        (DomainLinkStatus.REJECTED, DecidedBy.HUMAN)
    ]


# ---------------------------------------------------------------- R25: blocklist


def test_blocklisted_informed_site_is_rejected_without_reading(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    result = run(evaluator.evaluate(company, _candidate("rede-social.example")))

    assert result.outcome is EvaluationOutcome.DECIDED
    assert result.status is DomainLinkStatus.REJECTED
    assert result.reasons == ("BLOCKLISTED:SOCIAL",)
    assert result.counters == {"domain.blocklisted": 1}
    assert fakes.fetcher.calls == []
    links = run(_all_links(db_session, company.id))
    assert len(links) == 1
    assert links[0].status is DomainLinkStatus.REJECTED
    assert links[0].decided_by is DecidedBy.RULE
    assert list(links[0].reasons) == ["BLOCKLISTED:SOCIAL"]


@pytest.mark.parametrize("source", [DomainSource.HEURISTIC, DomainSource.SEARCH])
def test_blocklisted_weak_candidate_is_discarded_and_nothing_is_written(
    source: DomainSource,
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    result = run(evaluator.evaluate(company, _candidate("rede-social.example", source)))

    assert result.outcome is EvaluationOutcome.DISCARDED
    assert result.counters == {"domain.blocklisted": 1}
    assert fakes.fetcher.calls == []
    assert run(_all_links(db_session, company.id)) == []
    assert run(_domain_rows(db_session, "rede-social.example")) == []


# ---------------------------------------------------------------- R12, R29: leitura e ilegível


def test_home_404_on_informed_keeps_candidate_link_and_logs_unreadable(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
    log_lines: list[str],
) -> None:
    fakes.fetcher.add_status("https://morto.example/", FetchStatus.HTTP_ERROR, http_status=404)

    result = run(evaluator.evaluate(company, _candidate("morto.example")))

    assert result.outcome is EvaluationOutcome.UNREADABLE
    links = run(_all_links(db_session, company.id))
    assert [(link.status, link.decided_by) for link in links] == [
        (DomainLinkStatus.CANDIDATE, None)
    ]
    events = _events(log_lines, "domain.unreadable")
    assert len(events) == 1
    assert events[0]["reason"] == "NO_READABLE_PAGE"
    assert events[0]["persisted"] is True
    assert events[0]["domain"] == "morto.example"
    assert all(COMPANY_NAME not in line for line in log_lines)


def test_home_404_on_heuristic_creates_no_link_and_logs_not_persisted(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
    log_lines: list[str],
) -> None:
    fakes.fetcher.add_status("https://morto.example/", FetchStatus.HTTP_ERROR, http_status=404)

    result = run(evaluator.evaluate(company, _candidate("morto.example", DomainSource.HEURISTIC)))

    assert result.outcome is EvaluationOutcome.UNREADABLE
    assert run(_all_links(db_session, company.id)) == []
    events = _events(log_lines, "domain.unreadable")
    assert len(events) == 1
    assert events[0]["persisted"] is False


def test_needs_js_on_heuristic_marks_domain_and_counts_without_link(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    fakes.fetcher.add_html(
        "https://js.example/", "<html><body>Carregando</body></html>", needs_js=True
    )

    result = run(evaluator.evaluate(company, _candidate("js.example", DomainSource.HEURISTIC)))

    assert result.outcome is EvaluationOutcome.UNREADABLE
    assert result.counters == {"crawl.needs_js": 1}
    assert run(_all_links(db_session, company.id)) == []
    rows = run(_domain_rows(db_session, "js.example"))
    assert len(rows) == 1
    assert rows[0].needs_js is True


def test_503_on_informed_is_transient_and_writes_nothing(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    fakes.fetcher.add_status(
        "https://ocupado.example/",
        FetchStatus.HTTP_ERROR,
        http_status=503,
        retry_after_seconds=42.0,
    )

    result = run(evaluator.evaluate(company, _candidate("ocupado.example")))

    assert result.outcome is EvaluationOutcome.TRANSIENT
    assert result.retry_after_seconds == 42.0
    assert run(_all_links(db_session, company.id)) == []
    assert run(_domain_rows(db_session, "ocupado.example")) == []


def test_network_error_on_heuristic_is_transient_without_http_retry(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    run: Run,
    fakes: Fakes,
) -> None:
    fakes.fetcher.add_status("https://instavel.example/", FetchStatus.NETWORK_ERROR)

    result = run(
        evaluator.evaluate(company, _candidate("instavel.example", DomainSource.HEURISTIC))
    )

    assert result.outcome is EvaluationOutcome.TRANSIENT
    assert fakes.fetcher.calls == ["https://instavel.example/", "https://www.instavel.example/"]


def test_network_error_on_informed_retries_home_once_in_http(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    run: Run,
    fakes: Fakes,
) -> None:
    fakes.fetcher.add_status("https://so-http.example/", FetchStatus.NETWORK_ERROR)

    result = run(evaluator.evaluate(company, _candidate("so-http.example")))

    assert result.outcome is EvaluationOutcome.UNREADABLE
    assert fakes.fetcher.calls == [
        "https://so-http.example/",
        "https://www.so-http.example/",
        "http://so-http.example/",
    ]


def test_host_with_www_is_the_one_read_but_the_link_uses_canonical_fqdn(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    result = run(evaluator.evaluate(company, _candidate("wa.example"), host="www.wa.example"))

    assert result.outcome is EvaluationOutcome.UNREADABLE
    assert fakes.fetcher.calls == ["https://www.wa.example/"]
    links = run(_all_links(db_session, company.id))
    assert len(links) == 1
    assert run(_domain_rows(db_session, "wa.example"))


# ---------------------------------------------------------------- R7: desistência e canônico


def test_give_up_transient_on_registry_email_creates_candidate_and_logs(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    log_lines: list[str],
) -> None:
    candidate = _candidate("desistiu.example", DomainSource.REGISTRY_EMAIL, DomainLinkKind.EMAIL)

    run(evaluator.give_up_transient(company, candidate))

    links = run(_all_links(db_session, company.id))
    assert [(link.kind, link.status, link.decided_by) for link in links] == [
        (DomainLinkKind.EMAIL, DomainLinkStatus.CANDIDATE, None)
    ]
    events = _events(log_lines, "domain.unreadable")
    assert len(events) == 1
    assert events[0]["reason"] == "TRANSIENT_GAVE_UP"


def test_www_and_bare_candidates_share_one_domain_row(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    run(evaluator.evaluate(company, _candidate("www.canon.example")))
    run(evaluator.evaluate(company, _candidate("canon.example")))

    rows = run(_domain_rows(db_session, "canon.example"))
    assert len(rows) == 1
    domain_id = rows[0].id
    assert run(_domain_rows(db_session, "www.canon.example")) == []
    links = run(_all_links(db_session, company.id))
    assert {link.domain_id for link in links} == {domain_id}


# ---------------------------------------------------------------- T3-36: evidências e decisão

CNPJ = "11222333000181"
NAMED = "Empresa Exemplo Ltda"


@pytest.fixture
def named(make_company: MakeCompany) -> CompanyRow:
    return make_company(name=NAMED, cnpj=CNPJ, city="Niterói", state="RJ")


def _site(fakes: Fakes, host: str, fixture: str) -> None:
    register_site(fakes.fetcher, host, fixture)


def _link_of(links: list[CompanyDomainRow], kind: DomainLinkKind) -> CompanyDomainRow:
    return next(link for link in links if link.kind is kind)


def test_exact_cnpj_on_heuristic_confirms_with_one_linked_evidence(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _site(fakes, "exato.example", "com_cnpj_exato")

    result = run(evaluator.evaluate(named, _candidate("exato.example", DomainSource.HEURISTIC)))

    assert result.outcome is EvaluationOutcome.DECIDED
    assert result.status is DomainLinkStatus.CONFIRMED
    assert result.counters == {"domain.confirmed.heuristic": 1}
    assert fakes.fetcher.calls == ["https://exato.example/"]  # /contato não foi pedido
    links = run(links_of(db_session, named.id, "exato.example"))
    assert len(links) == 1
    link = links[0]
    assert (link.status, link.decided_by, link.inherited) == (
        DomainLinkStatus.CONFIRMED,
        DecidedBy.RULE,
        False,
    )
    assert link.rule_version == RULE_VERSION
    assert float(link.confidence or 0) == pytest.approx(0.99)
    evidence = run(evidence_of_link(db_session, link.id))
    assert [e.excerpt for e in evidence if e.kind is EvidenceKind.CNPJ_EXACT] == [
        "CNPJ 11.222.333/0001-81"
    ]
    assert evidence[0].captured_at == TEST_NOW


def test_reevaluating_does_not_duplicate_evidence_or_link(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _site(fakes, "exato.example", "com_cnpj_exato")
    candidate = _candidate("exato.example", DomainSource.HEURISTIC)

    run(evaluator.evaluate(named, candidate))
    run(evaluator.evaluate(named, candidate))

    links = run(links_of(db_session, named.id, "exato.example"))
    assert len(links) == 1
    assert len(run(evidence_of_link(db_session, links[0].id))) == 2  # CNPJ_EXACT + NAME_MATCH


def test_cnpj_found_on_contact_page_stops_there_and_reads_at_most_four_pages(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _site(fakes, "contato.example", "cnpj_no_contato")

    result = run(evaluator.evaluate(named, _candidate("contato.example", DomainSource.HEURISTIC)))

    assert result.status is DomainLinkStatus.CONFIRMED
    assert len(fakes.fetcher.calls) <= 4
    link = run(links_of(db_session, named.id, "contato.example"))[0]
    evidence = run(evidence_of_link(db_session, link.id))
    assert evidence[0].kind is EvidenceKind.CNPJ_EXACT
    assert evidence[0].source_url.endswith("/contato")


def test_name_only_on_registry_email_confirms_email_and_mirror_website(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _site(fakes, "nome.example", "so_nome")
    candidate = _candidate("nome.example", DomainSource.REGISTRY_EMAIL, DomainLinkKind.EMAIL)

    result = run(evaluator.evaluate(named, candidate))

    assert result.status is DomainLinkStatus.CONFIRMED
    links = run(links_of(db_session, named.id, "nome.example"))
    assert sorted(link.kind.value for link in links) == ["EMAIL", "WEBSITE"]
    assert {link.status for link in links} == {DomainLinkStatus.CONFIRMED}
    assert {link.source for link in links} == {DomainSource.REGISTRY_EMAIL}
    link_ids = [link.id for link in links]
    shown = [
        sorted((e.kind.value, e.excerpt) for e in run(evidence_of_link(db_session, link_id)))
        for link_id in link_ids
    ]
    assert shown[0] == shown[1] != []


def test_also_kinds_get_the_same_decision_and_evidence(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _site(fakes, "exato.example", "com_cnpj_exato")

    run(
        evaluator.evaluate(
            named,
            _candidate("exato.example", DomainSource.INFORMED),
            also_kinds=(DomainLinkKind.EMAIL,),
        )
    )

    links = run(links_of(db_session, named.id, "exato.example"))
    assert sorted(link.kind.value for link in links) == ["EMAIL", "WEBSITE"]
    assert {link.status for link in links} == {DomainLinkStatus.CONFIRMED}
    link_ids = [link.id for link in links]
    ids = [[e.id for e in run(evidence_of_link(db_session, link_id))] for link_id in link_ids]
    assert ids[0] == ids[1]
    assert ids[0]


def test_name_and_locality_on_heuristic_go_to_review_with_both_evidences(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _site(fakes, "local.example", "so_nome_com_localidade")
    home = (
        "<html><head><title>Empresa Exemplo</title></head><body><h1>Empresa Exemplo</h1>"
        '<a href="/contato">Contato</a></body></html>'
    )
    fakes.fetcher.add_html("https://local.example/", home)

    result = run(evaluator.evaluate(named, _candidate("local.example", DomainSource.HEURISTIC)))

    assert result.status is DomainLinkStatus.REVIEW_REQUIRED
    assert result.counters == {}
    link = run(links_of(db_session, named.id, "local.example"))[0]
    evidence = run(evidence_of_link(db_session, link.id))
    assert [e.kind for e in evidence] == [EvidenceKind.NAME_MATCH, EvidenceKind.CITY_STATE]
    assert evidence[1].excerpt == "Niterói/RJ"


def test_name_and_phone_area_code_record_only_the_ddd(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _site(fakes, "ddd.example", "so_nome_com_ddd")

    run(evaluator.evaluate(named, _candidate("ddd.example", DomainSource.HEURISTIC)))

    link = run(links_of(db_session, named.id, "ddd.example"))[0]
    evidence = run(evidence_of_link(db_session, link.id))
    area = [e for e in evidence if e.kind is EvidenceKind.AREA_CODE]
    assert [e.excerpt for e in area] == ["DDD 21"]
    assert "5555" not in run(all_text(db_session))


def test_other_root_cnpj_rejects_and_keeps_third_party_number_out(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _site(fakes, "outra.example", "com_cnpj_outra_raiz")

    result = run(evaluator.evaluate(named, _candidate("outra.example")))

    assert result.status is DomainLinkStatus.REJECTED
    assert result.reasons == ("CNPJ_OTHER_ROOT",)
    link = run(links_of(db_session, named.id, "outra.example"))[0]
    assert link.status is DomainLinkStatus.REJECTED
    evidence = run(evidence_of_link(db_session, link.id))
    assert [e.excerpt for e in evidence if e.kind is EvidenceKind.CNPJ_OTHER_ROOT] == [
        "CNPJ de outra raiz"
    ]


def test_decide_link_false_logs_decision_kept_without_confirmed_counter(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
    log_lines: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _site(fakes, "exato.example", "com_cnpj_exato")

    async def refuse(*_args: Any, **_kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(links_repo, "decide_link", refuse)

    result = run(evaluator.evaluate(named, _candidate("exato.example", DomainSource.HEURISTIC)))

    assert result.outcome is EvaluationOutcome.DISCARDED
    assert not any(key.startswith("domain.confirmed") for key in result.counters)
    assert len(_events(log_lines, "domain.decision_kept")) == 1
    assert _events(log_lines, "domain.decided") == []


def test_decided_log_has_no_excerpt_or_page_text(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    run: Run,
    fakes: Fakes,
    log_lines: list[str],
) -> None:
    _site(fakes, "exato.example", "com_cnpj_exato")

    run(evaluator.evaluate(named, _candidate("exato.example", DomainSource.HEURISTIC)))

    events = _events(log_lines, "domain.decided")
    assert len(events) == 1
    assert events[0]["status"] == "CONFIRMED"
    assert events[0]["decided_by"] == "RULE"
    assert events[0]["reasons"] == ["CNPJ_EXACT"]
    assert all("11.222.333" not in line and NAMED not in line for line in log_lines)


def test_writes_happen_in_one_transaction_in_the_fixed_order(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    run: Run,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _site(fakes, "exato.example", "com_cnpj_exato")
    order: list[str] = []
    sessions: set[int] = set()

    def spy(module: Any, name: str) -> None:
        original = getattr(module, name)

        async def wrapper(session: AsyncSession, *args: Any, **kwargs: Any) -> Any:
            order.append(name)
            sessions.add(id(session))
            assert session.in_transaction()
            return await original(session, *args, **kwargs)

        monkeypatch.setattr(module, name, wrapper)

    spy(domains_repo, "get_or_create_domain")
    spy(links_repo, "propose_link")
    spy(evidence_repo, "add_evidence")
    spy(links_repo, "attach_evidence")
    spy(links_repo, "decide_link")

    run(evaluator.evaluate(named, _candidate("exato.example", DomainSource.HEURISTIC)))

    assert [name for i, name in enumerate(order) if i == 0 or name != order[i - 1]] == [
        "get_or_create_domain",
        "propose_link",
        "add_evidence",
        "attach_evidence",
        "decide_link",
    ]
    assert len(sessions) == 1


# ---------------------------------------------------------------- T3-37: R13, R26, R27, R55


def _redirect_to_site(fakes: Fakes, origin: str, destination: str, fixture: str) -> None:
    """A home de `origin` devolve a home de `fixture` com `final_url` em `destination`."""
    html = (SITES_DIR / fixture / "home.html").read_text(encoding="utf-8")
    fakes.fetcher.add_html(
        f"https://{origin}/",
        html.replace("{{host}}", destination),
        final_url=f"https://{destination}/",
    )
    register_site(fakes.fetcher, destination, fixture)


async def _propose(
    session: AsyncSession,
    company: CompanyRow,
    fqdn: str,
    source: DomainSource = DomainSource.INFORMED,
    kind: DomainLinkKind = DomainLinkKind.WEBSITE,
) -> uuid.UUID:
    domain = await domains_repo.get_or_create_domain(session, fqdn)
    return await links_repo.propose_link(
        session,
        LinkProposal(company_id=company.id, domain_id=domain.id, kind=kind, source=source),
        now=TEST_NOW,
    )


async def _decide_as(
    session: AsyncSession,
    company: CompanyRow,
    fqdn: str,
    status: DomainLinkStatus,
    decided_by: DecidedBy,
    reasons: tuple[str, ...],
) -> None:
    domain = await domains_repo.get_or_create_domain(session, fqdn)
    await _propose(session, company, fqdn)
    applied = await links_repo.decide_link(
        session,
        LinkDecision(
            company_id=company.id,
            domain_id=domain.id,
            kind=DomainLinkKind.WEBSITE,
            source=DomainSource.INFORMED,
            status=status,
            decided_by=decided_by,
            inherited=False,
            rule_version=RULE_VERSION,
            confidence=0.9,
            reasons=reasons,
        ),
        now=TEST_NOW,
    )
    assert applied


def test_redirect_to_blocklist_rejects_original_and_never_reads_destination(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    company_id = named.id
    fakes.fetcher.add_html(
        "https://origem.example/", "<html></html>", final_url="https://rede-social.example/x"
    )

    result = run(evaluator.evaluate(named, _candidate("origem.example", DomainSource.HEURISTIC)))

    assert result.outcome is EvaluationOutcome.DECIDED
    assert result.status is DomainLinkStatus.REJECTED
    assert result.reasons == ("REDIRECT_BLOCKLISTED",)
    assert fakes.fetcher.calls == ["https://origem.example/"]
    link = run(links_of(db_session, company_id, "origem.example"))[0]
    assert (link.status, link.decided_by) == (DomainLinkStatus.REJECTED, DecidedBy.RULE)
    assert "REDIRECT_BLOCKLISTED" in link.reasons
    assert run(links_of(db_session, company_id, "rede-social.example")) == []


def test_redirect_to_free_email_provider_is_rejected(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    fakes.fetcher.add_html(
        "https://origem.example/", "<html></html>", final_url="https://correio-gratis.example/"
    )

    result = run(evaluator.evaluate(named, _candidate("origem.example")))

    assert result.reasons == ("REDIRECT_BLOCKLISTED",)
    assert run(links_of(db_session, named.id, "correio-gratis.example")) == []


def test_redirect_to_other_domain_links_the_destination_with_redirected_from(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    company_id = named.id
    _redirect_to_site(fakes, "origem.example", "destino.example", "com_cnpj_exato")

    result = run(evaluator.evaluate(named, _candidate("origem.example", DomainSource.HEURISTIC)))

    assert result.status is DomainLinkStatus.CONFIRMED
    link = run(links_of(db_session, company_id, "destino.example"))[0]
    assert link.source is DomainSource.HEURISTIC
    assert link.kind is DomainLinkKind.WEBSITE
    assert link.status is DomainLinkStatus.CONFIRMED
    assert list(link.reasons) == ["CNPJ_EXACT", "REDIRECTED_FROM:origem.example"]
    assert run(evidence_of_link(db_session, link.id))
    assert run(links_of(db_session, company_id, "origem.example")) == []


def test_redirect_to_subdomain_of_same_registrable_domain_is_not_a_redirect(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    company_id = named.id
    _redirect_to_site(fakes, "mesmo.example", "loja.mesmo.example", "com_cnpj_exato")

    run(evaluator.evaluate(named, _candidate("mesmo.example")))

    reasons = list(run(links_of(db_session, company_id, "mesmo.example"))[0].reasons)
    assert reasons == ["CNPJ_EXACT"]
    assert run(links_of(db_session, company_id, "loja.mesmo.example")) == []


def test_redirect_rejects_the_candidate_link_left_on_the_original_domain(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    company_id = named.id
    run(_propose(db_session, named, "origem.example", DomainSource.INFORMED))
    _redirect_to_site(fakes, "origem.example", "destino.example", "com_cnpj_exato")

    run(evaluator.evaluate(named, _candidate("origem.example", DomainSource.INFORMED)))

    original = run(links_of(db_session, company_id, "origem.example"))[0]
    assert (original.status, original.decided_by) == (DomainLinkStatus.REJECTED, DecidedBy.RULE)
    assert list(original.reasons) == ["REDIRECTED_TO:destino.example"]
    assert float(original.confidence or 0) == 0.0
    destination = run(links_of(db_session, company_id, "destino.example"))[0]
    assert destination.status is DomainLinkStatus.CONFIRMED


def test_redirect_to_shared_destination_goes_to_review(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    shared = run(domains_repo.get_or_create_domain(db_session, "destino.example"))
    run(domains_repo.mark_shared(db_session, shared.id, SharedReason.MANUAL, now=TEST_NOW))
    _redirect_to_site(fakes, "origem.example", "destino.example", "com_cnpj_exato")

    result = run(evaluator.evaluate(named, _candidate("origem.example")))

    assert result.status is DomainLinkStatus.REVIEW_REQUIRED
    link = run(links_of(db_session, named.id, "destino.example"))[0]
    assert link.status is DomainLinkStatus.REVIEW_REQUIRED
    assert "DOMAIN_SHARED" in link.reasons


def test_sixth_root_marks_domain_shared_counts_it_and_demotes_all_six(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    make_company: MakeCompany,
    cnpj_factory: CnpjFactory,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    for index in range(5):
        other = make_company(name=f"Outra {index}", cnpj=cnpj_factory.numeric())
        run(
            _decide_as(
                db_session,
                other,
                "plataforma.example",
                DomainLinkStatus.CONFIRMED,
                DecidedBy.RULE,
                ("CNPJ_EXACT",),
            )
        )
    _site(fakes, "plataforma.example", "com_cnpj_exato")

    result = run(evaluator.evaluate(named, _candidate("plataforma.example")))

    assert result.counters["domain.shared"] == 1
    domain = run(domain_row(db_session, "plataforma.example"))
    assert domain is not None
    assert domain.is_shared
    assert domain.shared_reason is SharedReason.LINK_ROOT_COUNT
    statuses = {
        link.status
        for link in run(
            db_session.scalars(
                select(CompanyDomainRow)
                .where(CompanyDomainRow.domain_id == domain.id)
                .execution_options(populate_existing=True)
            )
        )
    }
    assert statuses == {DomainLinkStatus.REVIEW_REQUIRED}


def test_exactly_at_threshold_does_not_mark_shared(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    make_company: MakeCompany,
    cnpj_factory: CnpjFactory,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    for index in range(4):
        other = make_company(name=f"Outra {index}", cnpj=cnpj_factory.numeric())
        run(
            _decide_as(
                db_session,
                other,
                "limite.example",
                DomainLinkStatus.CONFIRMED,
                DecidedBy.RULE,
                ("CNPJ_EXACT",),
            )
        )
    _site(fakes, "limite.example", "com_cnpj_exato")

    result = run(evaluator.evaluate(named, _candidate("limite.example")))

    assert "domain.shared" not in result.counters
    domain = run(domain_row(db_session, "limite.example"))
    assert domain is not None
    assert not domain.is_shared


def _registry_row(
    run: Run, db_session: AsyncSession, company: CompanyRow, fqdn: str, roots: int | None
) -> None:
    record = RegistryRecordUpsert(
        cnpj=company.cnpj,
        status=RegistryStatus.ACTIVE,
        status_date=None,
        is_head=cnpj_is_head(company.cnpj),
        legal_nature_code=None,
        cnae_main=None,
        email_domain=fqdn,
        email_domain_kind=EmailDomainKind.CORPORATE,
        snapshot="2026-11",
    )
    run(registry_repo.bulk_upsert_registry_records(db_session, [record], now=TEST_NOW))
    if roots is not None:
        run(
            registry_repo.set_email_domain_stats(
                db_session, email_domain=fqdn, root_count=roots, kind=EmailDomainKind.CORPORATE
            )
        )


def test_registry_root_count_above_threshold_marks_shared_before_evaluating(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _registry_row(run, db_session, named, "contab.example", 6)
    _site(fakes, "contab.example", "com_cnpj_exato")
    candidate = _candidate("contab.example", DomainSource.REGISTRY_EMAIL, DomainLinkKind.EMAIL)

    result = run(evaluator.evaluate(named, candidate))

    assert result.status is DomainLinkStatus.REVIEW_REQUIRED
    assert "DOMAIN_SHARED" in result.reasons
    assert "domain.shared" not in result.counters  # REGISTRY_ROOT_COUNT não soma (R27)
    domain = run(domain_row(db_session, "contab.example"))
    assert domain is not None
    assert domain.shared_reason is SharedReason.REGISTRY_ROOT_COUNT


def test_registry_root_count_null_or_missing_is_not_shared(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    _registry_row(run, db_session, named, "nulo.example", None)
    _site(fakes, "nulo.example", "com_cnpj_exato")
    _site(fakes, "semlinha.example", "com_cnpj_exato")

    first = run(
        evaluator.evaluate(
            named,
            _candidate("nulo.example", DomainSource.REGISTRY_EMAIL, DomainLinkKind.EMAIL),
        )
    )
    second = run(
        evaluator.evaluate(
            named,
            _candidate("semlinha.example", DomainSource.REGISTRY_EMAIL, DomainLinkKind.EMAIL),
        )
    )

    assert first.status is DomainLinkStatus.CONFIRMED
    assert second.status is DomainLinkStatus.CONFIRMED


async def _confirm_by_llm(session: AsyncSession, company: CompanyRow, fqdn: str) -> uuid.UUID:
    link_id = await _propose(session, company, fqdn)
    await _decide_as(  # zona cinzenta da regra: único ponto de onde o LLM confirma
        session,
        company,
        fqdn,
        DomainLinkStatus.REVIEW_REQUIRED,
        DecidedBy.RULE,
        ("NAME_COMPATIBLE", "WEAK_ORIGIN"),
    )
    await _decide_as(
        session,
        company,
        fqdn,
        DomainLinkStatus.CONFIRMED,
        DecidedBy.LLM,
        ("LLM_CONFIRMED",),
    )
    return link_id


def test_llm_confirmation_is_kept_on_gray_zone_and_new_evidence_is_linked(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
    log_lines: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    link_id = run(_confirm_by_llm(db_session, named, "nome.example"))
    _site(fakes, "nome.example", "so_nome")
    calls: list[int] = []
    original = links_repo.decide_link

    async def spy(*args: Any, **kwargs: Any) -> bool:
        calls.append(1)
        return await original(*args, **kwargs)

    monkeypatch.setattr(links_repo, "decide_link", spy)

    result = run(evaluator.evaluate(named, _candidate("nome.example", DomainSource.HEURISTIC)))

    assert calls == []
    assert result.outcome is EvaluationOutcome.DISCARDED
    assert result.status is DomainLinkStatus.CONFIRMED
    assert result.reasons == ("LLM_CONFIRMATION_KEPT",)
    link = run(links_of(db_session, named.id, "nome.example"))[0]
    assert (link.status, link.decided_by) == (DomainLinkStatus.CONFIRMED, DecidedBy.LLM)
    assert "LLM_CONFIRMATION_KEPT" not in link.reasons
    assert run(evidence_of_link(db_session, link_id))
    kept = _events(log_lines, "domain.decision_kept")
    assert [event["reason"] for event in kept] == ["LLM_CONFIRMATION_KEPT"]


def test_rule_wins_over_llm_confirmation_and_attaches_before_deciding(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run(_confirm_by_llm(db_session, named, "outra.example"))
    _site(fakes, "outra.example", "com_cnpj_outra_raiz")
    order: list[str] = []

    def spy(name: str) -> None:
        original = getattr(links_repo, name)

        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            order.append(name)
            return await original(*args, **kwargs)

        monkeypatch.setattr(links_repo, name, wrapper)

    spy("attach_evidence")
    spy("decide_link")

    result = run(evaluator.evaluate(named, _candidate("outra.example", DomainSource.HEURISTIC)))

    assert order == ["attach_evidence", "decide_link"]
    assert result.status is DomainLinkStatus.REJECTED
    link = run(links_of(db_session, named.id, "outra.example"))[0]
    assert (link.status, link.decided_by) == (DomainLinkStatus.REJECTED, DecidedBy.RULE)


def test_no_compatible_evidence_does_not_override_llm_confirmation(
    evaluator: CandidateEvaluator,
    named: CompanyRow,
    db_session: AsyncSession,
    run: Run,
    fakes: Fakes,
) -> None:
    run(_confirm_by_llm(db_session, named, "estac.example"))
    _site(fakes, "estac.example", "estacionado")

    result = run(evaluator.evaluate(named, _candidate("estac.example", DomainSource.HEURISTIC)))

    assert result.outcome is EvaluationOutcome.DISCARDED
    assert result.status is DomainLinkStatus.CONFIRMED
    link = run(links_of(db_session, named.id, "estac.example"))[0]
    assert (link.status, link.decided_by) == (DomainLinkStatus.CONFIRMED, DecidedBy.LLM)
