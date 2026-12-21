"""Fakes dos provedores (spec 00 §5.8). Sem rede, sem banco; não fabricam fatos (R24)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from app.domain.enums import (
    DnsStatus,
    EmailCheckStatus,
    FetchStatus,
    MatchDecision,
    MxStatus,
)
from app.domain.models import (
    CandidateDossier,
    CompanyIdentity,
    EmailVerificationResult,
    FetchedPage,
    HostResolution,
    MatchResult,
    MxHost,
    MxResolution,
    SearchResult,
)

_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)


class FakeSearchProvider:
    name: str = "fake"

    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.calls: list[tuple[str, int]] = []
        self._rules: list[tuple[str, tuple[SearchResult, ...]]] = []
        self._default: tuple[SearchResult, ...] = ()
        self._failures: list[Exception] = []

    def add_results(self, query_contains: str, results: Sequence[SearchResult]) -> None:
        self._rules.append((query_contains.lower(), tuple(results)))

    def set_default(self, results: Sequence[SearchResult]) -> None:
        self._default = tuple(results)

    def fail_next(self, error: Exception) -> None:
        self._failures.append(error)

    def reset(self) -> None:
        self._init_state()

    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        self.calls.append((query, limit))
        if self._failures:
            raise self._failures.pop(0)
        lowered = query.lower()
        for needle, results in self._rules:
            if needle in lowered:
                return list(results[:limit])
        return list(self._default[:limit])


class FakeCompanyMatcher:
    name: str = "fake"

    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.calls: list[tuple[CompanyIdentity, tuple[CandidateDossier, ...]]] = []
        self._decisions: dict[
            str, tuple[MatchDecision, float, tuple[str, ...], tuple[str, ...], tuple[str, ...]]
        ] = {}
        self._failures: list[Exception] = []

    def set_decision(
        self,
        fqdn: str,
        decision: MatchDecision,
        *,
        confidence: float = 0.9,
        evidence_ids: Sequence[str] = (),
        reasons: Sequence[str] = (),
        conflicts: Sequence[str] = (),
    ) -> None:
        self._decisions[fqdn] = (
            decision,
            confidence,
            tuple(evidence_ids),
            tuple(reasons),
            tuple(conflicts),
        )

    def fail_next(self, error: Exception) -> None:
        self._failures.append(error)

    def reset(self) -> None:
        self._init_state()

    async def match(
        self, company: CompanyIdentity, candidates: list[CandidateDossier]
    ) -> list[MatchResult]:
        self.calls.append((company, tuple(candidates)))
        if self._failures:
            raise self._failures.pop(0)
        out: list[MatchResult] = []
        for cand in candidates:
            configured = self._decisions.get(cand.fqdn)
            if configured is None:
                out.append(
                    MatchResult(
                        candidate_id=cand.candidate_id,
                        decision=MatchDecision.REVIEW_REQUIRED,
                        confidence=0.5,
                        reasons=("fake",),
                    )
                )
            else:
                decision, confidence, evidence_ids, reasons, conflicts = configured
                out.append(
                    MatchResult(
                        candidate_id=cand.candidate_id,
                        decision=decision,
                        confidence=confidence,
                        evidence_ids=evidence_ids,
                        reasons=reasons,
                        conflicts=conflicts,
                    )
                )
        return out


class FakeEmailVerifier:
    name: str = "fake"

    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.calls: list[str] = []
        self._statuses: dict[str, EmailCheckStatus] = {}
        self._failures: list[Exception] = []

    def set_status(self, email: str, status: EmailCheckStatus) -> None:
        self._statuses[email] = status

    def fail_next(self, error: Exception) -> None:
        self._failures.append(error)

    def reset(self) -> None:
        self._init_state()

    async def verify(self, email: str) -> EmailVerificationResult:
        self.calls.append(email)
        if self._failures:
            raise self._failures.pop(0)
        return EmailVerificationResult(
            email=email,
            status=self._statuses.get(email, EmailCheckStatus.UNKNOWN),
            provider=self.name,
            checked_at=_EPOCH,
        )


def _page_key(url: str) -> str:
    """Ignora a barra final quando o caminho é vazio (`https://a.example/`)."""
    scheme_end = url.find("://")
    if scheme_end >= 0 and url.endswith("/") and "/" not in url[scheme_end + 3 : -1]:
        return url[:-1]
    return url


class FakePageFetcher:
    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.calls: list[str] = []
        self._pages: dict[str, FetchedPage] = {}

    def add_html(
        self,
        url: str,
        html: str,
        *,
        final_url: str | None = None,
        content_type: str = "text/html; charset=utf-8",
        needs_js: bool = False,
    ) -> None:
        self._pages[_page_key(url)] = FetchedPage(
            requested_url=url,
            final_url=final_url or url,
            status=FetchStatus.OK,
            http_status=200,
            content_type=content_type,
            text=html,
            fetched_at=_EPOCH,
            needs_js=needs_js,
        )

    def add_status(
        self,
        url: str,
        status: FetchStatus,
        *,
        http_status: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        self._pages[_page_key(url)] = FetchedPage(
            requested_url=url,
            final_url=url,
            status=status,
            http_status=http_status,
            fetched_at=_EPOCH,
            retry_after_seconds=retry_after_seconds,
        )

    def reset(self) -> None:
        self._init_state()

    async def fetch(self, url: str) -> FetchedPage:
        self.calls.append(url)
        page = self._pages.get(_page_key(url))
        if page is None:
            return FetchedPage(
                requested_url=url,
                final_url=url,
                status=FetchStatus.HTTP_ERROR,
                http_status=404,
                fetched_at=_EPOCH,
            )
        return page.model_copy(update={"requested_url": url})


class FakeDnsResolver:
    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.host_calls: list[str] = []
        self.mx_calls: list[str] = []
        self._hosts: dict[str, list[Sequence[str] | DnsStatus]] = {}
        self._mx: dict[str, MxResolution] = {}

    def add_host(self, fqdn: str, addresses: Sequence[str] = ("203.0.113.10",)) -> None:
        self._hosts[fqdn] = [tuple(addresses)]

    def add_host_sequence(self, fqdn: str, answers: Sequence[Sequence[str] | DnsStatus]) -> None:
        self._hosts[fqdn] = list(answers)

    def set_host_status(self, fqdn: str, status: DnsStatus) -> None:
        self._hosts[fqdn] = [status]

    def add_mx(self, fqdn: str, hosts: Sequence[tuple[int, str]] | None = None) -> None:
        chosen = hosts if hosts is not None else ((10, f"mx.{fqdn}"),)
        self._mx[fqdn] = MxResolution(
            fqdn=fqdn,
            status=MxStatus.HAS_MX,
            hosts=tuple(MxHost(priority=p, exchange=h) for p, h in sorted(chosen)),
        )

    def set_mx_status(self, fqdn: str, status: MxStatus) -> None:
        self._mx[fqdn] = MxResolution(fqdn=fqdn, status=status)

    def reset(self) -> None:
        self._init_state()

    async def resolve_host(self, fqdn: str) -> HostResolution:
        self.host_calls.append(fqdn)
        answers = self._hosts.get(fqdn)
        if not answers:
            return HostResolution(fqdn=fqdn, status=DnsStatus.NXDOMAIN)
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, DnsStatus):
            return HostResolution(fqdn=fqdn, status=answer)
        return HostResolution(fqdn=fqdn, status=DnsStatus.RESOLVES, addresses=tuple(answer))

    async def resolve_mx(self, fqdn: str) -> MxResolution:
        self.mx_calls.append(fqdn)
        return self._mx.get(fqdn) or MxResolution(fqdn=fqdn, status=MxStatus.NO_MX)
