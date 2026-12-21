"""Fakes de provedores (spec 00 §5.8): busca, matcher, verificador, página e DNS."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import BudgetExceededError, ProviderTemporaryError, TariffNotFoundError
from app.core.tariffs import load_tariffs
from app.core.usage import Charge, report_usage
from app.domain.enums import (
    ContactType,
    Department,
    DnsStatus,
    DomainLinkKind,
    DomainSource,
    EmailCheckStatus,
    EvidenceSourceType,
    FetchStatus,
    MatchDecision,
    MxStatus,
    Step,
    StepOutcome,
)
from app.domain.models import (
    CandidateDossier,
    CompanyIdentity,
    ContactClassification,
    ExtractedContact,
    JobOptions,
    ReviewDecisionRow,
    SearchResult,
    StepContext,
    StepResult,
)
from app.providers.fakes import (
    FakeBudgetGate,
    FakeCompanyMatcher,
    FakeContactClassifier,
    FakeDnsResolver,
    FakeEmailVerifier,
    FakePageFetcher,
    FakeRateLimits,
    FakeReviewApplier,
    FakeSearchProvider,
    FakeStepHandler,
    FakeSuppressionChecker,
)

EPOCH = datetime(2000, 1, 1, tzinfo=UTC)


def _res(n: int, url: str = "https://x.example") -> SearchResult:
    return SearchResult(position=n, url=url)


def _company() -> CompanyIdentity:
    return CompanyIdentity(company_id=uuid4(), cnpj="12345678000195", cnpj_root="12345678")


def _cand(cid: str, fqdn: str) -> CandidateDossier:
    return CandidateDossier(
        candidate_id=cid,
        fqdn=fqdn,
        registrable_domain=fqdn,
        kind=DomainLinkKind.WEBSITE,
        source=DomainSource.SEARCH,
    )


# ---------- busca ----------


async def test_search_unconfigured_returns_empty_and_records_call() -> None:
    fake = FakeSearchProvider()
    assert await fake.search("q", limit=3) == []
    assert fake.calls == [("q", 3)]
    assert fake.name == "fake"


async def test_search_matches_case_insensitive_and_cuts_at_limit() -> None:
    fake = FakeSearchProvider()
    fake.add_results("exemplo", [_res(1), _res(2), _res(3)])
    assert len(await fake.search("Empresa EXEMPLO", limit=2)) == 2
    assert await fake.search("outra") == []


async def test_search_default_used_when_no_match() -> None:
    fake = FakeSearchProvider()
    fake.set_default([_res(1)])
    fake.add_results("abc", [_res(1), _res(2)])
    assert len(await fake.search("abc")) == 2
    assert len(await fake.search("zzz")) == 1


async def test_search_fail_next_raises_once_and_records() -> None:
    fake = FakeSearchProvider()
    fake.fail_next(ProviderTemporaryError("PROVIDER_TEMP"))
    with pytest.raises(ProviderTemporaryError):
        await fake.search("q")
    assert await fake.search("q") == []
    assert len(fake.calls) == 2


async def test_search_reset() -> None:
    fake = FakeSearchProvider()
    fake.set_default([_res(1)])
    await fake.search("q")
    fake.reset()
    assert fake.calls == []
    assert await fake.search("q") == []


# ---------- matcher ----------


async def test_matcher_default_review_required_in_order() -> None:
    fake = FakeCompanyMatcher()
    cands = [_cand("dom_001", "a.example"), _cand("dom_002", "b.example")]
    out = await fake.match(_company(), cands)
    assert [r.candidate_id for r in out] == ["dom_001", "dom_002"]
    for r in out:
        assert r.decision is MatchDecision.REVIEW_REQUIRED
        assert r.confidence == 0.5
        assert r.reasons == ("fake",)
    assert len(fake.calls) == 1


async def test_matcher_set_decision_returns_evidence_as_is() -> None:
    fake = FakeCompanyMatcher()
    fake.set_decision(
        "a.example",
        MatchDecision.CONFIRMED,
        evidence_ids=("ev_999",),
        reasons=("r",),
        conflicts=("c",),
    )
    out = await fake.match(
        _company(), [_cand("dom_001", "a.example"), _cand("dom_002", "b.example")]
    )
    assert out[0].decision is MatchDecision.CONFIRMED
    assert out[0].confidence == 0.9
    assert out[0].evidence_ids == ("ev_999",)
    assert out[0].reasons == ("r",)
    assert out[0].conflicts == ("c",)
    assert out[1].decision is MatchDecision.REVIEW_REQUIRED


async def test_matcher_empty_candidates_and_fail_next_and_reset() -> None:
    fake = FakeCompanyMatcher()
    assert await fake.match(_company(), []) == []
    fake.fail_next(ProviderTemporaryError("X"))
    with pytest.raises(ProviderTemporaryError):
        await fake.match(_company(), [_cand("dom_001", "a.example")])
    assert len(fake.calls) == 2
    fake.reset()
    assert fake.calls == []


# ---------- verificador ----------


async def test_verifier_default_unknown() -> None:
    fake = FakeEmailVerifier()
    r = await fake.verify("a@b.example")
    assert r.status is EmailCheckStatus.UNKNOWN
    assert r.provider == "fake"
    assert r.checked_at == EPOCH
    assert r.email == "a@b.example"
    assert fake.calls == ["a@b.example"]


async def test_verifier_set_status_fail_next_reset() -> None:
    fake = FakeEmailVerifier()
    fake.set_status("a@b.example", EmailCheckStatus.DELIVERABLE)
    assert (await fake.verify("a@b.example")).status is EmailCheckStatus.DELIVERABLE
    fake.fail_next(ProviderTemporaryError("X"))
    with pytest.raises(ProviderTemporaryError):
        await fake.verify("c@d.example")
    assert len(fake.calls) == 2
    fake.reset()
    assert (await fake.verify("a@b.example")).status is EmailCheckStatus.UNKNOWN


# ---------- página ----------


async def test_fetcher_default_404() -> None:
    fake = FakePageFetcher()
    p = await fake.fetch("https://a.example/x")
    assert p.status is FetchStatus.HTTP_ERROR
    assert p.http_status == 404
    assert p.final_url == "https://a.example/x"
    assert p.requested_url == "https://a.example/x"
    assert p.fetched_at == EPOCH
    assert fake.calls == ["https://a.example/x"]


async def test_fetcher_trailing_slash_equivalence_and_html() -> None:
    fake = FakePageFetcher()
    fake.add_html("https://a.example", "<p>oi</p>", needs_js=True)
    p = await fake.fetch("https://a.example/")
    assert p.status is FetchStatus.OK
    assert p.http_status == 200
    assert p.text == "<p>oi</p>"
    assert p.needs_js is True
    assert p.requested_url == "https://a.example/"
    assert p.content_type == "text/html; charset=utf-8"


async def test_fetcher_final_url_status_and_reset() -> None:
    fake = FakePageFetcher()
    fake.add_html("https://a.example/a", "x", final_url="https://a.example/b")
    assert (await fake.fetch("https://a.example/a")).final_url == "https://a.example/b"
    fake.add_status(
        "https://a.example/c", FetchStatus.HTTP_ERROR, http_status=503, retry_after_seconds=7
    )
    p = await fake.fetch("https://a.example/c")
    assert (p.status, p.http_status, p.retry_after_seconds) == (FetchStatus.HTTP_ERROR, 503, 7)
    assert p.text is None
    fake.reset()
    assert fake.calls == []
    assert (await fake.fetch("https://a.example/a")).http_status == 404


# ---------- DNS ----------


async def test_dns_defaults() -> None:
    fake = FakeDnsResolver()
    h = await fake.resolve_host("a.example")
    m = await fake.resolve_mx("a.example")
    assert h.status is DnsStatus.NXDOMAIN
    assert m.status is MxStatus.NO_MX
    assert fake.host_calls == ["a.example"]
    assert fake.mx_calls == ["a.example"]


async def test_dns_add_host_and_mx() -> None:
    fake = FakeDnsResolver()
    fake.add_host("a.example")
    fake.add_mx("a.example")
    h = await fake.resolve_host("a.example")
    assert h.status is DnsStatus.RESOLVES
    assert h.addresses == ("203.0.113.10",)
    m = await fake.resolve_mx("a.example")
    assert m.status is MxStatus.HAS_MX
    assert [(x.priority, x.exchange) for x in m.hosts] == [(10, "mx.a.example")]
    fake.add_mx("b.example", [(20, "m2.b.example"), (5, "m1.b.example")])
    m2 = await fake.resolve_mx("b.example")
    assert [x.priority for x in m2.hosts] == [5, 20]


async def test_dns_status_forcing() -> None:
    fake = FakeDnsResolver()
    fake.set_host_status("a.example", DnsStatus.TEMPORARY_ERROR)
    fake.set_mx_status("a.example", MxStatus.NULL_MX)
    assert (await fake.resolve_host("a.example")).status is DnsStatus.TEMPORARY_ERROR
    assert (await fake.resolve_mx("a.example")).status is MxStatus.NULL_MX


async def test_dns_host_sequence_repeats_last_and_reset() -> None:
    fake = FakeDnsResolver()
    fake.add_host_sequence("a.example", [["203.0.113.1"], ["10.0.0.1"], DnsStatus.NXDOMAIN])
    got = [await fake.resolve_host("a.example") for _ in range(4)]
    assert got[0].addresses == ("203.0.113.1",)
    assert got[1].addresses == ("10.0.0.1",)
    assert got[2].status is DnsStatus.NXDOMAIN
    assert got[2].addresses == ()
    assert got[3].status is DnsStatus.NXDOMAIN
    fake.reset()
    assert fake.host_calls == []
    assert (await fake.resolve_host("a.example")).status is DnsStatus.NXDOMAIN


# ---------- Fakes II: classificador, supressão, limites, revisão, handler ----------


def _extracted(value: str = "a@x.example") -> ExtractedContact:
    return ExtractedContact(
        type=ContactType.EMAIL,
        normalized_value=value,
        page_url="https://x.example/",
        source_type=EvidenceSourceType.PAGE_TEXT,
    )


def test_classifier_default_unknown_and_configured() -> None:
    fake = FakeContactClassifier()
    c = _extracted()
    assert fake.classify(c) == ContactClassification(
        department=Department.UNKNOWN, confidence=0.0, rule_id=None
    )
    forced = ContactClassification(department=Department.SALES, confidence=0.8, rule_id="r")
    fake.set_classification("a@x.example", forced)
    assert fake.classify(c) == forced
    assert fake.classify(_extracted("b@x.example")).department is Department.UNKNOWN
    assert len(fake.calls) == 3
    fake.reset()
    assert fake.calls == []
    assert fake.classify(c).department is Department.UNKNOWN


async def test_suppression_default_and_suppress() -> None:
    fake = FakeSuppressionChecker()
    key = (ContactType.EMAIL, "a@x.example")
    other = (ContactType.PHONE, "11999999999")
    assert await fake.is_suppressed(*key) is False
    assert await fake.filter_suppressed([key, other]) == set()
    fake.suppress(*key)
    assert await fake.is_suppressed(*key) is True
    assert await fake.filter_suppressed([key, other]) == {key}
    assert fake.calls[0] == key
    fake.reset()
    assert fake.calls == []
    assert await fake.is_suppressed(*key) is False


async def test_rate_limits_records_events_and_concurrency() -> None:
    fake = FakeRateLimits()

    async with fake.host("a"), fake.host("a"):
        pass
    async with fake.provider("brave"):
        pass
    async with fake.exclusive("k"):
        pass
    async with fake.host("a"):
        pass
    assert fake.events == [
        ("host", "a"),
        ("host", "a"),
        ("provider", "brave"),
        ("exclusive", "k"),
        ("host", "a"),
    ]
    assert fake.max_concurrent[("host", "a")] == 2
    assert fake.max_concurrent[("provider", "brave")] == 1
    fake.defer_provider("brave", 5)
    assert fake.deferred == [("brave", 5)]
    fake.reset()
    assert fake.events == []
    assert fake.max_concurrent == {}
    assert fake.deferred == []


def _rows(*lines: int) -> list[ReviewDecisionRow]:
    return [ReviewDecisionRow(line=n, company_domain_id="x", decision_raw="") for n in lines]


async def test_review_applier_default_skips_all() -> None:
    fake = FakeReviewApplier()
    rows = _rows(2, 3)
    report = await fake(cast(AsyncSession, None), rows, now=EPOCH)
    assert (report.applied, report.unchanged, report.skipped, report.rejected) == (0, 0, 2, 0)
    assert [(o.line, o.result) for o in report.outcomes] == [(2, "skipped"), (3, "skipped")]
    assert fake.calls == [tuple(rows)]


async def test_review_applier_set_outcome_and_totals() -> None:
    fake = FakeReviewApplier()
    fake.set_outcome(2, "applied")
    fake.set_outcome(3, "rejected", reason="REVIEW_X")
    fake.set_outcome(4, "unchanged")
    report = await fake(cast(AsyncSession, None), _rows(2, 3, 4, 5), now=EPOCH)
    assert (report.applied, report.unchanged, report.skipped, report.rejected) == (1, 1, 1, 1)
    assert report.outcomes[1].reason == "REVIEW_X"


def test_review_applier_rejected_requires_reason() -> None:
    with pytest.raises(ValueError, match="reason"):
        FakeReviewApplier().set_outcome(3, "rejected")


async def test_review_applier_fail_next_and_reset() -> None:
    fake = FakeReviewApplier()
    fake.fail_next(ProviderTemporaryError("x"))
    with pytest.raises(ProviderTemporaryError):
        await fake(cast(AsyncSession, None), _rows(2), now=EPOCH)
    assert len(fake.calls) == 1
    await fake(cast(AsyncSession, None), _rows(2), now=EPOCH)
    fake.reset()
    assert fake.calls == []


def _ctx(company_id: UUID | None = None, step: Step = Step.REGISTRY) -> StepContext:
    return StepContext(
        job_id=uuid4(),
        job_item_id=uuid4(),
        company_id=company_id or uuid4(),
        step=step,
        options=JobOptions(),
        attempt=1,
    )


async def test_step_handler_default_done_with_default_next() -> None:
    fake = FakeStepHandler(Step.REGISTRY)
    ctx = _ctx()
    result = await fake.handle(ctx)
    assert result == StepResult(outcome=StepOutcome.DONE, next_step=Step.DOMAIN_FREE)
    assert fake.calls == [ctx]
    assert fake.step is Step.REGISTRY


async def test_step_handler_constructor_result() -> None:
    res = StepResult(outcome=StepOutcome.SKIPPED, next_step=Step.CONTACTS)
    assert await FakeStepHandler(Step.REGISTRY, result=res).handle(_ctx()) == res


async def test_step_handler_per_company_result_and_error() -> None:
    fake = FakeStepHandler(Step.REGISTRY)
    mine, other = uuid4(), uuid4()
    res = StepResult(outcome=StepOutcome.SKIPPED, next_step=None)
    fake.set_result(res, company_id=mine)
    assert await fake.handle(_ctx(mine)) == res
    assert (await fake.handle(_ctx(other))).outcome is StepOutcome.DONE
    fake.set_error(ProviderTemporaryError("x"), company_id=other)
    with pytest.raises(ProviderTemporaryError):
        await fake.handle(_ctx(other))
    assert (await fake.handle(_ctx(mine))) == res
    fake.set_error(ProviderTemporaryError("y"))
    with pytest.raises(ProviderTemporaryError):
        await fake.handle(_ctx(mine))
    with pytest.raises(ProviderTemporaryError):
        await fake.handle(_ctx())
    assert len(fake.calls) == 6


async def test_step_handler_global_result_overrides_default() -> None:
    fake = FakeStepHandler(Step.CONTACTS)
    res = StepResult(outcome=StepOutcome.SKIPPED, next_step=Step.VALIDATE_FREE)
    fake.set_result(res)
    assert await fake.handle(_ctx(step=Step.CONTACTS)) == res


def _gate(limit: Decimal | None = None) -> FakeBudgetGate:
    return FakeBudgetGate(
        load_tariffs(), FrozenClock(datetime(2027, 1, 1, tzinfo=UTC)), limit_usd=limit
    )


async def test_budget_normal_exit_settles() -> None:
    gate = _gate()
    async with gate.charge(job_id=uuid4(), provider="brave", operation="search", units=2) as ch:
        assert not ch.settled
    assert ch.settled
    assert gate.spent_usd == Decimal("0.010000")
    assert gate.charges == [ch]
    assert ch.actual_units == 2
    assert ch.actual_cost_usd == Decimal("0.010000")


async def test_budget_exception_without_report_releases() -> None:
    gate = _gate()
    with pytest.raises(ProviderTemporaryError):
        async with gate.charge(job_id=None, provider="brave", operation="search") as ch:
            raise ProviderTemporaryError("x")
    assert ch.settled
    assert ch.actual_units == 0
    assert ch.actual_cost_usd == Decimal(0)
    assert gate.spent_usd == Decimal(0)
    assert gate.charges == [ch]


async def test_budget_exception_with_report_settles() -> None:
    gate = _gate()

    async def body() -> Charge:
        async with gate.charge(job_id=None, provider="brave", operation="search") as c:
            report_usage(units=1)
            ch_box.append(c)
            raise ProviderTemporaryError("x")

    ch_box: list[Charge] = []
    with pytest.raises(ProviderTemporaryError):
        await body()
    ch = ch_box[0]
    assert gate.spent_usd == Decimal("0.005000")
    assert ch.settled


async def test_budget_limit_denies_before_body() -> None:
    gate = _gate(Decimal("0.004"))
    ran = False
    with pytest.raises(BudgetExceededError):
        async with gate.charge(job_id=None, provider="brave", operation="search", units=1):
            ran = True
    assert not ran
    assert gate.denied == [("brave", "search", 1)]
    assert gate.charges == []


async def test_budget_limit_accumulates_spent() -> None:
    gate = _gate(Decimal("0.005"))
    async with gate.charge(job_id=None, provider="brave", operation="search"):
        pass
    with pytest.raises(BudgetExceededError):
        async with gate.charge(job_id=None, provider="brave", operation="search"):
            pass
    assert await gate.remaining(uuid4()) == Decimal("0")


async def test_budget_zero_cost_never_denied() -> None:
    gate = _gate(Decimal(0))
    async with gate.charge(job_id=None, provider="fake", operation="search", units=5) as ch:
        pass
    assert ch.settled
    assert gate.denied == []
    assert gate.spent_usd == Decimal(0)


async def test_budget_report_usage_reaches_charge() -> None:
    gate = _gate()
    async with gate.charge(job_id=None, provider="brave", operation="search") as ch:
        report_usage(actual_cost_usd=Decimal("0.02"), metadata={"outcome": "ok"})
    assert ch.reported
    assert ch.metadata == {"outcome": "ok"}
    assert gate.spent_usd == Decimal("0.02")


async def test_budget_report_usage_zero_units_costs_zero() -> None:
    gate = _gate()
    async with gate.charge(job_id=None, provider="brave", operation="search", units=3) as ch:
        report_usage(units=0)
    assert ch.actual_cost_usd == Decimal(0)
    assert gate.spent_usd == Decimal(0)


async def test_budget_report_after_exit_raises() -> None:
    gate = _gate()
    async with gate.charge(job_id=None, provider="brave", operation="search") as ch:
        pass
    with pytest.raises(RuntimeError):
        ch.report(units=1)


async def test_budget_units_zero_is_value_error() -> None:
    gate = _gate()
    with pytest.raises(ValueError, match="units"):
        async with gate.charge(job_id=None, provider="brave", operation="search", units=0):
            pass


async def test_budget_unknown_tariff() -> None:
    gate = _gate()
    with pytest.raises(TariffNotFoundError):
        async with gate.charge(job_id=None, provider="nope", operation="search"):
            pass


async def test_budget_remaining_unlimited_set_limit_and_reset() -> None:
    gate = _gate()
    assert await gate.remaining(uuid4()) == Decimal("Infinity")
    gate.set_limit(Decimal("1"))
    async with gate.charge(job_id=None, provider="brave", operation="search"):
        pass
    assert await gate.remaining(uuid4()) == Decimal("0.995000")
    gate.reset()
    assert gate.charges == []
    assert gate.spent_usd == Decimal(0)
    assert await gate.remaining(uuid4()) == Decimal("Infinity")
