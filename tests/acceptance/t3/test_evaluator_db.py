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

from app.domain.enums import (
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    FetchStatus,
)
from app.repositories import domains as domains_repo
from app.repositories.models import CompanyDomainRow, CompanyRow, DomainRow
from app.services.domain_discovery.candidates import Candidate
from app.services.domain_discovery.evaluator import CandidateEvaluator, EvaluationOutcome
from tests.conftest import TEST_NOW, Fakes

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
    assert fakes.fetcher.calls == ["https://instavel.example/"]


def test_network_error_on_informed_retries_home_once_in_http(
    evaluator: CandidateEvaluator,
    company: CompanyRow,
    run: Run,
    fakes: Fakes,
) -> None:
    fakes.fetcher.add_status("https://so-http.example/", FetchStatus.NETWORK_ERROR)

    result = run(evaluator.evaluate(company, _candidate("so-http.example")))

    assert result.outcome is EvaluationOutcome.UNREADABLE
    assert fakes.fetcher.calls == ["https://so-http.example/", "http://so-http.example/"]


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
