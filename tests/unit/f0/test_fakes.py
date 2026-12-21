"""Fakes de provedores (spec 00 §5.8): busca, matcher, verificador, página e DNS."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.errors import ProviderTemporaryError
from app.domain.enums import (
    DnsStatus,
    DomainLinkKind,
    DomainSource,
    EmailCheckStatus,
    FetchStatus,
    MatchDecision,
    MxStatus,
)
from app.domain.models import CandidateDossier, CompanyIdentity, SearchResult
from app.providers.fakes import (
    FakeCompanyMatcher,
    FakeDnsResolver,
    FakeEmailVerifier,
    FakePageFetcher,
    FakeSearchProvider,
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
