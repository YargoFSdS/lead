"""`finish_step` com Postgres real (spec 03 R7; plano T3-26; testes `[db]`)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import (
    CompanyDomainState,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Step,
)
from app.repositories.models import CompanyDomainRow, CompanyRow, DomainRow
from app.services.domain_discovery.step_common import finish_step

NOW = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
Run = Callable[..., Any]
CompanyMaker = Callable[..., CompanyRow]


def _link(
    db_session: AsyncSession,
    run: Run,
    company: CompanyRow,
    fqdn: str,
    status: DomainLinkStatus,
) -> None:
    domain = DomainRow(
        id=uuid.uuid4(),
        fqdn=fqdn,
        registrable_domain=fqdn,
        is_shared=False,
        shared_reason=None,
    )
    db_session.add(domain)
    run(db_session.flush())
    decided_by = None if status is DomainLinkStatus.CANDIDATE else DecidedBy.RULE
    db_session.add(
        CompanyDomainRow(
            id=uuid.uuid4(),
            company_id=company.id,
            domain_id=domain.id,
            kind=DomainLinkKind.WEBSITE,
            status=status,
            source=DomainSource.INFORMED,
            decided_by=decided_by,
            inherited=False,
            reasons=[],
            created_at=NOW,
            updated_at=NOW,
        )
    )
    run(db_session.flush())


def _state(db_session: AsyncSession, run: Run, company: CompanyRow) -> CompanyDomainState:
    run(db_session.refresh(company))
    return CompanyDomainState(company.domain_state)


def test_confirmed_link_keeps_confirmed(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker
) -> None:
    company = make_company(name="Exemplo Ltda")
    _link(db_session, run, company, "confirmada.example", DomainLinkStatus.CONFIRMED)
    state = run(finish_step(db_session, company.id, Step.DOMAIN_FREE, searched=False, now=NOW))
    assert state is CompanyDomainState.CONFIRMED
    assert _state(db_session, run, company) is CompanyDomainState.CONFIRMED


def test_only_review_required_gives_review_required(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker
) -> None:
    company = make_company(name="Exemplo Ltda")
    _link(db_session, run, company, "revisar.example", DomainLinkStatus.REVIEW_REQUIRED)
    state = run(finish_step(db_session, company.id, Step.DOMAIN_FREE, searched=False, now=NOW))
    assert state is CompanyDomainState.REVIEW_REQUIRED
    assert _state(db_session, run, company) is CompanyDomainState.REVIEW_REQUIRED


def test_no_decided_link_in_free_step_gives_free_exhausted(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker
) -> None:
    company = make_company(name="Exemplo Ltda")
    _link(db_session, run, company, "rejeitada.example", DomainLinkStatus.REJECTED)
    state = run(finish_step(db_session, company.id, Step.DOMAIN_FREE, searched=False, now=NOW))
    assert state is CompanyDomainState.FREE_EXHAUSTED
    assert _state(db_session, run, company) is CompanyDomainState.FREE_EXHAUSTED


def test_paid_step_with_search_gives_not_found_and_records_search(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker
) -> None:
    company = make_company(name="Exemplo Ltda")
    state = run(finish_step(db_session, company.id, Step.DOMAIN_PAID, searched=True, now=NOW))
    assert state is CompanyDomainState.NOT_FOUND
    run(db_session.refresh(company))
    assert company.domain_state == CompanyDomainState.NOT_FOUND
    assert company.last_search_at == NOW


def test_paid_step_without_search_keeps_last_search_at(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker
) -> None:
    company = make_company(name="Exemplo Ltda")
    before = company.last_search_at
    state = run(finish_step(db_session, company.id, Step.DOMAIN_PAID, searched=False, now=NOW))
    assert state is CompanyDomainState.FREE_EXHAUSTED
    run(db_session.refresh(company))
    assert company.last_search_at == before


def test_review_company_with_only_rejected_returns_to_free_exhausted(
    db_session: AsyncSession, run: Run, make_company: CompanyMaker
) -> None:
    company = make_company(name="Exemplo Ltda")
    _link(db_session, run, company, "virou.example", DomainLinkStatus.REVIEW_REQUIRED)
    run(finish_step(db_session, company.id, Step.DOMAIN_FREE, searched=False, now=NOW))
    assert _state(db_session, run, company) is CompanyDomainState.REVIEW_REQUIRED
    stmt = select(CompanyDomainRow).where(CompanyDomainRow.company_id == company.id)
    link = run(db_session.execute(stmt)).scalar_one()
    link.status = DomainLinkStatus.REJECTED
    run(db_session.flush())
    state = run(finish_step(db_session, company.id, Step.DOMAIN_FREE, searched=False, now=NOW))
    assert state is CompanyDomainState.FREE_EXHAUSTED
    assert _state(db_session, run, company) is CompanyDomainState.FREE_EXHAUSTED
