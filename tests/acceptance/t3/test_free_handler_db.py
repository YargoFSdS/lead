"""`DomainFreeHandler` I: pré-condições, camada conhecida, herança e fim de etapa (plano T3-39).

Spec 03, R1, R2, R4, R6, R7. Testes `[db]` com `run`, `db_session`, `make_company`, `deps`,
`handlers` e `fakes`. Estados e vínculos de preparo são gravados direto pelos repositórios.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import RetryableError
from app.core.normalize import normalize_fqdn
from app.domain.deps import Deps
from app.domain.enums import (
    CompanyDomainState,
    ContactOrigin,
    ContactType,
    DnsStatus,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    FetchStatus,
    SharedReason,
    Step,
    StepOutcome,
)
from app.domain.models import JobOptions, StepContext, StepResult
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import domains as domains_repo
from app.repositories.models import CompanyRow, ContactRow
from app.repositories.types import LinkProposal
from app.services.domain_discovery.free_handler import DomainFreeHandler
from tests.conftest import TEST_NOW, Fakes
from tests.fixtures.t3.banco import links_of
from tests.fixtures.t3.sites import register_site

Run = Callable[..., Any]
MakeCompany = Callable[..., CompanyRow]
CNPJ = "11222333000181"
NAME = "Empresa Exemplo Ltda"
SOURCE_DIR = Path(__file__).resolve().parents[3] / "app" / "services" / "domain_discovery"


@pytest.fixture
def company(make_company: MakeCompany, db_session: AsyncSession, run: Run) -> CompanyRow:
    row = make_company(name=NAME, cnpj=CNPJ, city="Niterói", state="RJ")
    run(companies_repo.set_eligibility(db_session, row.id, Eligibility.ELIGIBLE, now=TEST_NOW))
    return row


def _ctx(company_id: uuid.UUID, attempt: int = 1) -> StepContext:
    return StepContext(
        job_id=uuid.uuid4(),
        job_item_id=uuid.uuid4(),
        company_id=company_id,
        step=Step.DOMAIN_FREE,
        options=JobOptions(),
        attempt=attempt,
    )


def _handler(handlers: dict[Step, Any]) -> DomainFreeHandler:
    handler = handlers[Step.DOMAIN_FREE]
    assert isinstance(handler, DomainFreeHandler)
    return handler


def _informed(
    db_session: AsyncSession, run: Run, company: CompanyRow, fqdn: str, *, at: Any = TEST_NOW
) -> None:
    async def _go() -> None:
        domain = await domains_repo.get_or_create_domain(db_session, fqdn)
        await links_repo.propose_link(
            db_session,
            LinkProposal(
                company_id=company.id,
                domain_id=domain.id,
                kind=DomainLinkKind.WEBSITE,
                source=DomainSource.INFORMED,
            ),
            now=at,
        )

    run(_go())


def _state(db_session: AsyncSession, run: Run, company: CompanyRow, state: str, days: int) -> None:
    moment = TEST_NOW - timedelta(days=days)
    run(
        companies_repo.set_domain_state(
            db_session, company.id, CompanyDomainState(state), now=moment, force=True
        )
    )


def _events(log_lines: list[str], name: str) -> list[dict[str, Any]]:
    parsed = [json.loads(line) for line in log_lines]
    return [item for item in parsed if item.get("event") == name]


def _id(company: CompanyRow) -> uuid.UUID:
    identity = inspect(company).identity
    assert identity is not None
    return identity[0]  # type: ignore[no-any-return]


def _handle(handlers: dict[Step, Any], run: Run, company: CompanyRow) -> StepResult:
    result = run(_handler(handlers).handle(_ctx(_id(company))))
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


# ---------------------------------------------------------------- R6


class _Forbidden:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"DOMAIN_FREE tocou em {name}")


def test_free_step_never_touches_search_matcher_or_budget(
    deps: Deps, company: CompanyRow, handlers: dict[Step, Any], fakes: Fakes,
    db_session: AsyncSession, run: Run,
) -> None:  # fmt: skip
    register_site(fakes.fetcher, "exato.example", "com_cnpj_exato")
    _informed(db_session, run, company, "exato.example")
    locked = dataclasses.replace(
        deps, search=_Forbidden(), matcher=_Forbidden(), budget=_Forbidden()
    )  # type: ignore[arg-type]
    handler = DomainFreeHandler(
        locked,
        blocklist=_handler(handlers)._blocklist,
        is_free_email=_handler(handlers)._is_free_email,
    )

    result = run(handler.handle(_ctx(company.id)))

    assert result.outcome is StepOutcome.DONE


@pytest.mark.parametrize(
    "module", ["free_handler", "candidates", "evaluator", "pages", "shared_domains"]
)
def test_free_modules_do_not_import_paid_flow(module: str) -> None:
    text = (SOURCE_DIR / f"{module}.py").read_text(encoding="utf-8")
    assert "search_flow" not in text
    for line in text.splitlines():
        if "company_matching" in line:
            assert line.strip().startswith(("#", '"""')) or "company_matching.ddd" in line


# ---------------------------------------------------------------- R1


def test_not_eligible_is_skipped_without_next_step(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    run(
        companies_repo.set_eligibility(db_session, company.id, Eligibility.INELIGIBLE, now=TEST_NOW)
    )
    _informed(db_session, run, company, "exato.example")

    result = _handle(handlers, run, company)

    assert (result.outcome, result.next_step) == (StepOutcome.SKIPPED, None)
    assert fakes.fetcher.calls == []


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        ("CONFIRMED", Step.CONTACTS),
        ("FREE_EXHAUSTED", Step.DOMAIN_PAID),
        ("REVIEW_REQUIRED", Step.DOMAIN_PAID),
        ("NOT_FOUND", Step.DOMAIN_PAID),
    ],
)
def test_state_within_ttl_without_signal_is_skipped_with_stored_next_step(
    state: str, expected: Step, company: CompanyRow, handlers: dict[Step, Any],
    db_session: AsyncSession, run: Run, fakes: Fakes,
) -> None:  # fmt: skip
    _state(db_session, run, company, state, 10)

    result = _handle(handlers, run, company)

    assert (result.outcome, result.next_step, result.counters) == (
        StepOutcome.SKIPPED,
        expected,
        {},
    )
    assert fakes.fetcher.calls == []


def test_new_informed_link_after_state_runs_the_step(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    register_site(fakes.fetcher, "exato.example", "com_cnpj_exato")
    _state(db_session, run, company, "FREE_EXHAUSTED", 10)
    _informed(db_session, run, company, "exato.example", at=TEST_NOW)

    result = _handle(handlers, run, company)

    assert result.outcome is StepOutcome.DONE
    assert result.next_step is Step.CONTACTS
    assert result.counters["domain.confirmed.informed"] == 1


def test_new_registry_email_contact_after_state_runs_the_step(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    register_site(fakes.fetcher, "exato.example", "com_cnpj_exato")
    _state(db_session, run, company, "FREE_EXHAUSTED", 10)
    db_session.add(
        ContactRow(
            id=uuid.uuid4(),
            company_id=company.id,
            type=ContactType.EMAIL,
            normalized_value="contato@exato.example",
            value_hash=hashlib.sha256(b"contato@exato.example").hexdigest(),
            origin=ContactOrigin.REGISTRY,
            first_seen_at=TEST_NOW,
            last_seen_at=TEST_NOW,
        )
    )
    run(db_session.flush())

    result = _handle(handlers, run, company)

    assert result.outcome is StepOutcome.DONE
    assert result.counters["domain.confirmed.registry_email"] == 1


def test_pending_state_runs_and_old_state_runs(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run
) -> None:
    _state(db_session, run, company, "FREE_EXHAUSTED", 91)

    result = _handle(handlers, run, company)

    assert result.outcome is StepOutcome.DONE


# ---------------------------------------------------------------- R2: frescor


def test_fresh_confirmed_link_costs_nothing_and_blocks_inheritance(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes, make_company: MakeCompany,
) -> None:  # fmt: skip
    register_site(fakes.fetcher, "exato.example", "com_cnpj_exato")
    _informed(db_session, run, company, "exato.example")
    first = _handle(handlers, run, company)
    assert first.next_step is Step.CONTACTS
    _state(db_session, run, company, "FREE_EXHAUSTED", 91)  # validade vencida
    fakes.fetcher.calls.clear()
    before = run(links_of(db_session, _id(company), "exato.example"))[0].updated_at

    result = _handle(handlers, run, company)

    assert fakes.fetcher.calls == []
    assert result.outcome is StepOutcome.DONE
    assert result.next_step is Step.CONTACTS
    assert run(links_of(db_session, _id(company), "exato.example"))[0].updated_at == before


# ---------------------------------------------------------------- R4 e R7


def test_inherits_from_root_when_nothing_confirmed(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    make_company: MakeCompany, fakes: Fakes,
) -> None:  # fmt: skip
    matrix = make_company(name="Matriz Ltda", cnpj="11222333000100")
    register_site(fakes.fetcher, "exato.example", "com_cnpj_exato")
    _informed(db_session, run, matrix, "exato.example")
    run(links_repo.recompute_company_domain_state(db_session, matrix.id, now=TEST_NOW))
    # a matriz confirma pelo próprio handler
    run(companies_repo.set_eligibility(db_session, matrix.id, Eligibility.ELIGIBLE, now=TEST_NOW))
    _handle(handlers, run, matrix)

    result = _handle(handlers, run, company)

    assert result.next_step is Step.CONTACTS
    assert result.counters.get("domain.confirmed.group") == 1
    assert _reload(db_session, run, company).domain_state is CompanyDomainState.CONFIRMED


def test_nothing_found_ends_free_exhausted_and_counts_only_on_done(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    log_lines: list[str],
) -> None:  # fmt: skip
    result = _handle(handlers, run, company)

    assert (result.outcome, result.next_step) == (StepOutcome.DONE, Step.DOMAIN_PAID)
    assert result.counters == {"domain.heuristic_dns_miss": 6, "domain.free_exhausted": 1}
    assert _reload(db_session, run, company).domain_state is CompanyDomainState.FREE_EXHAUSTED
    summary = _events(log_lines, "domain.summary")
    assert len(summary) == 1
    assert NAME not in json.dumps(summary)


def test_review_required_counts_and_goes_to_paid(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    register_site(fakes.fetcher, "exato.example", "com_cnpj_exato")
    _informed(db_session, run, company, "exato.example")
    domain = run(domains_repo.get_or_create_domain(db_session, "exato.example"))
    run(domains_repo.mark_shared(db_session, domain.id, SharedReason.MANUAL, now=TEST_NOW))

    result = _handle(handlers, run, company)

    assert result.counters.get("domain.review_required") == 1
    assert result.next_step is Step.DOMAIN_PAID


# ---------------------------------------------------------------- T3-40: heurística (R10, R11)

HEUR = "empresaexemplo.example"  # primeiro candidato de "Empresa Exemplo Ltda"


def _handle_attempt(
    handlers: dict[Step, Any], run: Run, company: CompanyRow, attempt: int
) -> StepResult:
    result = run(_handler(handlers).handle(_ctx(_id(company), attempt)))
    assert isinstance(result, StepResult)
    return result


def test_heuristic_www_only_resolves_fetches_www_and_links_canonical_fqdn(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    fakes.dns.add_host(f"www.{HEUR}")
    register_site(fakes.fetcher, f"www.{HEUR}", "com_cnpj_exato")

    result = _handle(handlers, run, company)

    assert result.counters.get("domain.confirmed.heuristic") == 1
    assert [url for url in fakes.fetcher.calls if url.startswith("https://www.")]
    links = run(links_of(db_session, company.id, HEUR))
    assert [link.status for link in links] == [DomainLinkStatus.CONFIRMED]
    assert run(links_of(db_session, _id(company), f"www.{HEUR}")) == []


def test_heuristic_stops_at_first_confirmed(
    company: CompanyRow, handlers: dict[Step, Any], run: Run, fakes: Fakes
) -> None:
    fakes.dns.add_host(HEUR)
    fakes.dns.add_host("exemplo.example")
    register_site(fakes.fetcher, HEUR, "com_cnpj_exato")

    _handle(handlers, run, company)

    assert "exemplo.example" not in fakes.dns.host_calls
    assert "empresaexemplo.test" not in fakes.dns.host_calls


def test_heuristic_dns_miss_persists_nothing_and_fetches_no_page(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    result = _handle(handlers, run, company)

    assert result.counters["domain.heuristic_dns_miss"] == 6
    assert fakes.fetcher.calls == []
    assert run(links_of(db_session, company.id, HEUR)) == []


def test_heuristic_temporary_dns_error_is_not_a_miss_and_logs(
    company: CompanyRow, handlers: dict[Step, Any], run: Run, fakes: Fakes,
    log_lines: list[str],
) -> None:  # fmt: skip
    for host in (HEUR, f"www.{HEUR}"):
        fakes.dns.set_host_status(host, DnsStatus.TEMPORARY_ERROR)

    result = _handle(handlers, run, company)

    assert result.counters["domain.heuristic_dns_miss"] == 5
    events = _events(log_lines, "domain.candidate_transient")
    assert [(e["domain"], e["dns_status"]) for e in events] == [(HEUR, "TEMPORARY_ERROR")]


def test_heuristic_temporary_error_on_one_name_and_miss_on_other_is_transient(
    company: CompanyRow, handlers: dict[Step, Any], run: Run, fakes: Fakes,
    log_lines: list[str],
) -> None:  # fmt: skip
    fakes.dns.set_host_status(f"www.{HEUR}", DnsStatus.TEMPORARY_ERROR)

    result = _handle(handlers, run, company)

    assert result.counters["domain.heuristic_dns_miss"] == 5
    assert len(_events(log_lines, "domain.candidate_transient")) == 1


def test_heuristic_page_transient_discards_candidate_without_failing(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes, log_lines: list[str],
) -> None:  # fmt: skip
    fakes.dns.add_host(HEUR)
    fakes.fetcher.add_status(f"https://{HEUR}/", FetchStatus.TIMEOUT)

    result = _handle_attempt(handlers, run, company, 3)

    assert result.outcome is StepOutcome.DONE
    assert run(links_of(db_session, company.id, HEUR)) == []
    assert len(_events(log_lines, "domain.candidate_transient")) == 1


def test_skipped_candidates_do_not_count_toward_the_limit(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    domain = run(domains_repo.get_or_create_domain(db_session, HEUR))
    run(domains_repo.mark_shared(db_session, domain.id, SharedReason.MANUAL, now=TEST_NOW))
    base = _handler(handlers)
    settings = base._deps.settings.model_copy(update={"max_heuristic_candidates": 2})
    handler = DomainFreeHandler(
        dataclasses.replace(base._deps, settings=settings),
        blocklist=base._blocklist,
        is_free_email=base._is_free_email,
        heuristic_tlds=base._heuristic_tlds,
    )

    run(handler.handle(_ctx(company.id)))

    assert fakes.dns.host_calls == [
        "empresaexemplo.test",
        "www.empresaexemplo.test",
        "exemplo.example",
        "www.exemplo.example",
    ]


def test_blocklisted_and_free_email_candidates_are_skipped_without_counting(
    company: CompanyRow, handlers: dict[Step, Any], run: Run, fakes: Fakes
) -> None:
    base = _handler(handlers)
    handler = DomainFreeHandler(
        base._deps,
        blocklist=base._blocklist,
        is_free_email=lambda fqdn: fqdn.startswith("empresaexemplo."),
        heuristic_tlds=base._heuristic_tlds,
    )

    result = run(handler.handle(_ctx(company.id)))

    assert result.counters["domain.heuristic_dns_miss"] == 4
    assert all(
        not host.startswith(("empresaexemplo", "www.empresaexemplo"))
        for host in fakes.dns.host_calls
    )


# ------------------------------------------------ T3-40: falha temporária (R7, D3-2)


def _strong_transient(
    db_session: AsyncSession, run: Run, company: CompanyRow, fakes: Fakes, fqdn: str,
    retry_after: float | None,
) -> None:  # fmt: skip
    _informed(db_session, run, company, fqdn)
    fakes.fetcher.add_status(
        f"https://{fqdn}/", FetchStatus.TIMEOUT, retry_after_seconds=retry_after
    )


@pytest.mark.parametrize("attempt", [1, 2])
def test_strong_transient_raises_domain_transient_with_largest_retry_after(
    attempt: int, company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession,
    run: Run, fakes: Fakes,
) -> None:  # fmt: skip
    _strong_transient(db_session, run, company, fakes, "a.example", 5.0)
    _strong_transient(db_session, run, company, fakes, "b.example", 30.0)

    with pytest.raises(RetryableError) as raised:
        _handle_attempt(handlers, run, company, attempt)

    assert raised.value.code == "DOMAIN_TRANSIENT"
    assert raised.value.retry_after_seconds == 30.0
    assert _reload(db_session, run, company).domain_state is CompanyDomainState.PENDING


def test_strong_transient_without_retry_after_raises_with_none(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    _strong_transient(db_session, run, company, fakes, "a.example", None)

    with pytest.raises(RetryableError) as raised:
        _handle_attempt(handlers, run, company, 1)

    assert raised.value.retry_after_seconds is None


def test_strong_transient_on_last_attempt_gives_up_and_closes_by_r7(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes, log_lines: list[str],
) -> None:  # fmt: skip
    _strong_transient(db_session, run, company, fakes, "a.example", 5.0)

    result = _handle_attempt(handlers, run, company, 3)

    assert (result.outcome, result.next_step) == (StepOutcome.DONE, Step.DOMAIN_PAID)
    assert result.counters["domain.free_exhausted"] == 1
    assert [e["reason"] for e in _events(log_lines, "domain.unreadable")] == ["TRANSIENT_GAVE_UP"]
    assert run(links_of(db_session, company.id, "a.example"))[0].status is (
        DomainLinkStatus.CANDIDATE
    )


def test_strong_transient_with_another_confirmed_never_raises(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes,
) -> None:  # fmt: skip
    _strong_transient(db_session, run, company, fakes, "a.example", 5.0)
    _informed(db_session, run, company, "exato.example")
    register_site(fakes.fetcher, "exato.example", "com_cnpj_exato")

    result = _handle_attempt(handlers, run, company, 1)

    assert (result.outcome, result.next_step) == (StepOutcome.DONE, Step.CONTACTS)


# ------------------------------------------ T3-41: orçamento de tempo e retomada (R56, R2)


def _slow_parked_heuristics(
    handlers: dict[Step, Any], run: Run, company: CompanyRow, fakes: Fakes, clock: Any,
    seconds: float,
) -> list[str]:  # fmt: skip
    """Todos os candidatos de heurística resolvem, servem `estacionado` e custam `seconds`."""
    all_names: list[str] = run(_handler(handlers)._heuristic_candidates(company))
    names = [fqdn for fqdn in all_names if normalize_fqdn(fqdn) is not None]
    for fqdn in all_names:
        fakes.dns.add_host(fqdn)
        register_site(fakes.fetcher, fqdn, "estacionado")
    original = fakes.dns.resolve_host

    async def slow(fqdn: str) -> Any:
        if fqdn in names:  # só o candidato avaliado custa; ".test" não é FQDN válido
            clock.advance(seconds)
        return await original(fqdn)

    fakes.dns.resolve_host = slow  # type: ignore[method-assign]
    return names


def test_time_under_budget_changes_nothing(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes, clock: Any, log_lines: list[str],
) -> None:  # fmt: skip
    names = _slow_parked_heuristics(handlers, run, company, fakes, clock, 1.0)

    result = _handle_attempt(handlers, run, company, 1)

    assert result.counters["domain.free_exhausted"] == 1
    assert _events(log_lines, "domain.time_budget_gave_up") == []
    assert len(names) > 2


def test_budget_exceeded_on_first_attempt_raises_and_stops_before_next_candidate(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes, clock: Any,
) -> None:  # fmt: skip
    names = _slow_parked_heuristics(handlers, run, company, fakes, clock, 100.0)

    with pytest.raises(RetryableError) as raised:
        _handle_attempt(handlers, run, company, 1)

    assert raised.value.code == "DOMAIN_TIME_BUDGET"
    assert _reload(db_session, run, company).domain_state is CompanyDomainState.PENDING
    assert [c for c in fakes.dns.host_calls if c in names] == names[:2]  # o terceiro nem começa
    assert not any(names[2] in url for url in fakes.fetcher.calls)


def test_budget_exceeded_on_last_attempt_gives_up_and_closes_by_r7(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes, clock: Any, log_lines: list[str],
) -> None:  # fmt: skip
    _slow_parked_heuristics(handlers, run, company, fakes, clock, 100.0)

    result = _handle_attempt(handlers, run, company, 3)

    assert (result.outcome, result.next_step) == (StepOutcome.DONE, Step.DOMAIN_PAID)
    assert result.counters["domain.free_exhausted"] == 1
    events = _events(log_lines, "domain.time_budget_gave_up")
    assert [(e["step"], e["attempt"]) for e in events] == [("DOMAIN_FREE", 3)]
    assert events[0]["candidates_left"] >= 1
    assert "company_name" not in events[0]


def test_fresh_rejected_heuristic_is_skipped_without_dns_on_retry(
    company: CompanyRow, handlers: dict[Step, Any], db_session: AsyncSession, run: Run,
    fakes: Fakes, clock: Any,
) -> None:  # fmt: skip
    names = _slow_parked_heuristics(handlers, run, company, fakes, clock, 100.0)
    with pytest.raises(RetryableError):
        _handle_attempt(handlers, run, company, 1)
    fakes.dns.host_calls.clear()

    with contextlib.suppress(RetryableError):  # 100 s por candidato: pode estourar de novo
        _handle_attempt(handlers, run, company, 2)

    asked = {call.removeprefix("www.") for call in fakes.dns.host_calls}
    assert not asked & set(names[:2])
    assert names[2] in asked
