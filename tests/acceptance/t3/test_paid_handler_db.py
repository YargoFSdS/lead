"""`DomainPaidHandler` I: pré-condições, herança, busca e fim de etapa (plano T3-45).

Spec 03, R4, R7, R31, R32, R37. Testes `[db]` com `run`, `db_session`, `make_company`, `deps`,
`handlers` e `fakes`. Estados e vínculos de preparo são gravados direto pelos repositórios/ORM.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ProviderAuthError
from app.domain.enums import (
    CompanyDomainState,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    Step,
    StepOutcome,
)
from app.domain.models import JobOptions, SearchResult, StepContext, StepResult
from app.repositories import companies as companies_repo
from app.repositories.models import CompanyDomainRow, CompanyRow, DomainRow
from app.services.domain_discovery.paid_handler import DomainPaidHandler
from tests.conftest import TEST_NOW, Fakes

Run = Callable[..., Any]
MakeCompany = Callable[..., CompanyRow]
NAME = "Empresa Exemplo Ltda"
ROOT = "11222333"


@pytest.fixture
def company(make_company: MakeCompany, db_session: AsyncSession, run: Run) -> CompanyRow:
    row = make_company(name=NAME, cnpj=ROOT + "000181", city="Niterói", state="RJ")
    run(companies_repo.set_eligibility(db_session, row.id, Eligibility.ELIGIBLE, now=TEST_NOW))
    run(
        companies_repo.set_domain_state(
            db_session, row.id, CompanyDomainState.FREE_EXHAUSTED, now=TEST_NOW, force=True
        )
    )
    return row


def _ctx(company: CompanyRow, *, search: bool = True, llm: bool = False) -> StepContext:
    return StepContext(
        job_id=uuid.uuid4(),
        job_item_id=uuid.uuid4(),
        company_id=company.id,
        step=Step.DOMAIN_PAID,
        options=JobOptions(search_enabled=search, llm_enabled=llm),
        attempt=1,
    )


def _handle(
    handlers: dict[Step, Any], run: Run, company: CompanyRow, **options: bool
) -> StepResult:
    handler = handlers[Step.DOMAIN_PAID]
    assert isinstance(handler, DomainPaidHandler)
    result = run(handler.handle(_ctx(company, **options)))
    assert isinstance(result, StepResult)
    return result


def _reload(db_session: AsyncSession, run: Run, company: CompanyRow) -> CompanyRow:
    async def _go() -> CompanyRow:
        await db_session.flush()
        row = await companies_repo.get_company(db_session, company.id)
        assert row is not None
        await db_session.refresh(row)
        return row

    return run(_go())


def _link(
    db_session: AsyncSession,
    run: Run,
    company: CompanyRow,
    fqdn: str,
    status: DomainLinkStatus,
) -> None:
    domain = DomainRow(
        id=uuid.uuid4(), fqdn=fqdn, registrable_domain=fqdn, is_shared=False, shared_reason=None
    )
    db_session.add(domain)
    run(db_session.flush())
    db_session.add(
        CompanyDomainRow(
            id=uuid.uuid4(),
            company_id=company.id,
            domain_id=domain.id,
            kind=DomainLinkKind.WEBSITE,
            status=status,
            source=DomainSource.INFORMED,
            decided_by=DecidedBy.RULE,
            inherited=False,
            reasons=[],
            created_at=TEST_NOW,
            updated_at=TEST_NOW,
        )
    )
    run(db_session.flush())


def _set_state(
    db_session: AsyncSession, run: Run, company: CompanyRow, state: CompanyDomainState
) -> None:
    run(companies_repo.set_domain_state(db_session, company.id, state, now=TEST_NOW, force=True))


def _no_paid_activity(fakes: Fakes) -> None:
    assert fakes.search.calls == []
    assert fakes.budget.charges == []


# ---------------------------------------------------------------- R31, passos 1 e 2


def test_not_eligible_is_skipped_without_next_step(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    run(
        companies_repo.set_eligibility(db_session, company.id, Eligibility.INELIGIBLE, now=TEST_NOW)
    )

    result = _handle(handlers, run, company)

    assert (result.outcome, result.next_step) == (StepOutcome.SKIPPED, None)
    _no_paid_activity(fakes)


def test_confirmed_state_is_skipped_towards_contacts(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    _set_state(db_session, run, company, CompanyDomainState.CONFIRMED)

    result = _handle(handlers, run, company)

    assert (result.outcome, result.next_step) == (StepOutcome.SKIPPED, Step.CONTACTS)
    _no_paid_activity(fakes)


def test_search_and_llm_off_is_skipped_touching_nothing(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    result = _handle(handlers, run, company, search=False, llm=False)

    assert result.outcome is StepOutcome.SKIPPED
    assert result.next_step is Step.VALIDATE_FREE
    _no_paid_activity(fakes)
    assert _reload(db_session, run, company).domain_state is CompanyDomainState.FREE_EXHAUSTED


# ---------------------------------------------------------------- R31 passo 3 (R4)


def test_inheritance_confirms_without_charge(
    company: CompanyRow, make_company: MakeCompany, handlers: dict[Step, Any],
    db_session: AsyncSession, run: Run, fakes: Fakes,
) -> None:  # fmt: skip
    root_mate = make_company(name=NAME, cnpj=ROOT + "000262", city="Campinas", state="SP")
    _link(db_session, run, root_mate, "empresa-exemplo.example", DomainLinkStatus.CONFIRMED)

    result = _handle(handlers, run, company)

    assert (result.outcome, result.next_step) == (StepOutcome.DONE, Step.CONTACTS)
    assert result.counters.get("domain.confirmed.group") == 1
    _no_paid_activity(fakes)
    assert _reload(db_session, run, company).domain_state is CompanyDomainState.CONFIRMED


# ---------------------------------------------------------------- R32


def test_review_required_company_with_only_search_is_skipped(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    _link(db_session, run, company, "talvez.example", DomainLinkStatus.REVIEW_REQUIRED)
    _set_state(db_session, run, company, CompanyDomainState.REVIEW_REQUIRED)

    result = _handle(handlers, run, company)

    assert result.outcome is StepOutcome.SKIPPED
    assert result.next_step is Step.VALIDATE_FREE
    _no_paid_activity(fakes)
    assert _reload(db_session, run, company).domain_state is CompanyDomainState.REVIEW_REQUIRED


def test_not_found_within_retry_window_is_skipped_without_charge(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    _set_state(db_session, run, company, CompanyDomainState.NOT_FOUND)
    run(companies_repo.mark_searched(db_session, company.id, now=TEST_NOW - timedelta(days=30)))

    result = _handle(handlers, run, company)

    assert (result.outcome, result.next_step) == (StepOutcome.SKIPPED, Step.VALIDATE_FREE)
    _no_paid_activity(fakes)


# ---------------------------------------------------------------- R37


def test_empty_search_marks_not_found_and_searched(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    result = _handle(handlers, run, company)

    assert (result.outcome, result.next_step) == (StepOutcome.DONE, Step.VALIDATE_FREE)
    assert result.counters.get("domain.not_found") == 1
    assert result.counters.get("search.requests") == 1
    row = _reload(db_session, run, company)
    assert row.domain_state is CompanyDomainState.NOT_FOUND
    assert row.last_search_at is not None


def test_search_error_keeps_state_and_last_search(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    fakes.search.fail_next(ProviderAuthError("", error_code="SEARCH_AUTH"))

    with pytest.raises(ProviderAuthError):
        _handle(handlers, run, company)

    row = _reload(db_session, run, company)
    assert row.domain_state is CompanyDomainState.FREE_EXHAUSTED
    assert row.last_search_at is None


def test_transient_candidate_still_marks_searched_and_does_not_raise(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    fakes.search.set_default(
        [SearchResult(position=1, url="https://fora-do-ar.example/", title="t", snippet="s")]
    )

    result = _handle(handlers, run, company)

    assert result.outcome is StepOutcome.DONE
    assert _reload(db_session, run, company).last_search_at is not None


def test_paid_step_never_generates_heuristic_candidates(
    company: CompanyRow, handlers: dict[Step, Any], run: Run, fakes: Fakes
) -> None:
    _handle(handlers, run, company)

    assert fakes.dns.host_calls == []
