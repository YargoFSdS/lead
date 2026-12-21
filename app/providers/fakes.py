"""Fakes dos provedores (spec 00 §5.8). Sem rede, sem banco; não fabricam fatos (R24)."""

from __future__ import annotations

from collections import Counter
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, SystemClock
from app.core.errors import BudgetExceededError
from app.core.tariffs import Tariffs
from app.core.usage import Charge, current_charge
from app.domain.enums import (
    ContactType,
    Department,
    DnsStatus,
    EmailCheckStatus,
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
    EmailVerificationResult,
    ExtractedContact,
    FetchedPage,
    HostResolution,
    MatchResult,
    MxHost,
    MxResolution,
    ReviewDecisionReport,
    ReviewDecisionRow,
    ReviewRowOutcome,
    SearchResult,
    StepContext,
    StepResult,
)
from app.domain.pipeline import DEFAULT_NEXT

if TYPE_CHECKING:
    from app.domain import ports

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


class FakeContactClassifier:
    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.calls: list[ExtractedContact] = []
        self._by_value: dict[str, ContactClassification] = {}

    def set_classification(
        self, normalized_value: str, classification: ContactClassification
    ) -> None:
        self._by_value[normalized_value] = classification

    def reset(self) -> None:
        self._init_state()

    def classify(self, contact: ExtractedContact) -> ContactClassification:
        self.calls.append(contact)
        return self._by_value.get(
            contact.normalized_value,
            ContactClassification(department=Department.UNKNOWN, confidence=0.0, rule_id=None),
        )


class FakeSuppressionChecker:
    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.calls: list[tuple[ContactType, str]] = []
        self._suppressed: set[tuple[ContactType, str]] = set()

    def suppress(self, contact_type: ContactType, normalized_value: str) -> None:
        self._suppressed.add((contact_type, normalized_value))

    def reset(self) -> None:
        self._init_state()

    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool:
        self.calls.append((contact_type, normalized_value))
        return (contact_type, normalized_value) in self._suppressed

    async def filter_suppressed(
        self, items: Sequence[tuple[ContactType, str]]
    ) -> set[tuple[ContactType, str]]:
        self.calls.extend(items)
        return {item for item in items if item in self._suppressed}


class FakeRateLimits:
    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.events: list[tuple[str, str]] = []
        self.max_concurrent: dict[tuple[str, str], int] = {}
        self.deferred: list[tuple[str, float]] = []
        self._open: Counter[tuple[str, str]] = Counter()

    def reset(self) -> None:
        self._init_state()

    @asynccontextmanager
    async def _block(self, kind: str, key: str) -> AsyncIterator[None]:
        entry = (kind, key)
        self.events.append(entry)
        self._open[entry] += 1
        self.max_concurrent[entry] = max(self.max_concurrent.get(entry, 0), self._open[entry])
        try:
            yield
        finally:
            self._open[entry] -= 1

    def host(self, host: str) -> AbstractAsyncContextManager[None]:
        return self._block("host", host)

    def provider(self, provider: str) -> AbstractAsyncContextManager[None]:
        return self._block("provider", provider)

    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]:
        return self._block("exclusive", key)

    def defer_provider(self, provider: str, seconds: float) -> None:
        self.deferred.append((provider, seconds))


_Outcome = Literal["applied", "unchanged", "skipped", "rejected"]


class FakeReviewApplier:
    def __init__(self) -> None:
        self._init_state()

    def _init_state(self) -> None:
        self.calls: list[tuple[ReviewDecisionRow, ...]] = []
        self._outcomes: dict[int, tuple[_Outcome, str | None]] = {}
        self._failures: list[Exception] = []

    def set_outcome(self, line: int, result: _Outcome, *, reason: str | None = None) -> None:
        if result == "rejected" and reason is None:
            raise ValueError("reason é obrigatório quando result == 'rejected'")
        self._outcomes[line] = (result, reason)

    def fail_next(self, error: Exception) -> None:
        self._failures.append(error)

    def reset(self) -> None:
        self._init_state()

    async def __call__(
        self, session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime
    ) -> ReviewDecisionReport:
        self.calls.append(tuple(rows))
        if self._failures:
            raise self._failures.pop(0)
        outcomes: list[ReviewRowOutcome] = []
        for row in rows:
            result, reason = self._outcomes.get(row.line, ("skipped", None))
            outcomes.append(ReviewRowOutcome(line=row.line, result=result, reason=reason))
        count = Counter(o.result for o in outcomes)
        return ReviewDecisionReport(
            applied=count["applied"],
            unchanged=count["unchanged"],
            skipped=count["skipped"],
            rejected=count["rejected"],
            outcomes=tuple(outcomes),
        )


class FakeStepHandler:
    def __init__(self, step: Step, *, result: StepResult | None = None) -> None:
        self.step = step
        self.calls: list[StepContext] = []
        self._default = result or StepResult(outcome=StepOutcome.DONE, next_step=DEFAULT_NEXT[step])
        self._results: dict[UUID, StepResult] = {}
        self._errors: dict[UUID, Exception] = {}
        self._global_result: StepResult | None = None
        self._global_error: Exception | None = None

    def set_result(self, result: StepResult, *, company_id: UUID | None = None) -> None:
        if company_id is None:
            self._global_result = result
            self._global_error = None
        else:
            self._results[company_id] = result
            self._errors.pop(company_id, None)

    def set_error(self, error: Exception, *, company_id: UUID | None = None) -> None:
        if company_id is None:
            self._global_error = error
            self._global_result = None
        else:
            self._errors[company_id] = error
            self._results.pop(company_id, None)

    async def handle(self, ctx: StepContext) -> StepResult:
        self.calls.append(ctx)
        if self._global_error is not None:
            raise self._global_error
        if ctx.company_id in self._errors:
            raise self._errors[ctx.company_id]
        if ctx.company_id in self._results:
            return self._results[ctx.company_id]
        return self._global_result or self._default


class FakeBudgetGate:
    """Segue §5.4.8 em memória: não grava `provider_usage` nem conhece status de job."""

    def __init__(self, tariffs: Tariffs, clock: Clock, *, limit_usd: Decimal | None = None) -> None:
        self._tariffs = tariffs
        self._clock = clock
        self._limit = limit_usd
        self._init_state()

    def _init_state(self) -> None:
        self.charges: list[Charge] = []
        self.denied: list[tuple[str, str, int]] = []
        self.spent_usd: Decimal = Decimal(0)

    def set_limit(self, limit_usd: Decimal | None) -> None:
        self._limit = limit_usd

    def reset(self) -> None:
        self._limit = None
        self._init_state()

    @asynccontextmanager
    async def charge(
        self, *, job_id: UUID | None, provider: str, operation: str, units: int = 1
    ) -> AsyncIterator[Charge]:
        if units < 1:
            raise ValueError("units deve ser >= 1")
        today = self._clock.now().date()
        estimated = self._tariffs.cost(provider, operation, units, today)
        if estimated > 0 and self._limit is not None and self.spent_usd + estimated > self._limit:
            self.denied.append((provider, operation, units))
            raise BudgetExceededError("sem saldo no orçamento")
        charge = Charge(provider, operation, units, estimated)
        self.charges.append(charge)
        token = current_charge.set(charge)
        settle = False
        try:
            yield charge
            settle = True
        except BaseException:
            settle = charge.reported
            raise
        finally:
            current_charge.reset(token)
            charge.settled = True
            if settle:
                real_units = charge.actual_units if charge.actual_units is not None else units
                real_cost = (
                    charge.actual_cost_usd
                    if charge.actual_cost_usd is not None
                    else self._tariffs.cost(provider, operation, real_units, today)
                )
            else:
                real_units, real_cost = 0, Decimal(0)
            charge.actual_units = real_units
            charge.actual_cost_usd = real_cost
            self.spent_usd += real_cost

    async def remaining(self, job_id: UUID) -> Decimal:
        if self._limit is None:
            return Decimal("Infinity")
        return self._limit - self.spent_usd


if TYPE_CHECKING:
    _search: ports.SearchProvider = FakeSearchProvider()
    _matcher: ports.CompanyMatcher = FakeCompanyMatcher()
    _email: ports.EmailVerifier = FakeEmailVerifier()
    _fetcher: ports.PageFetcher = FakePageFetcher()
    _dns: ports.DnsResolver = FakeDnsResolver()
    _classifier: ports.ContactClassifier = FakeContactClassifier()
    _suppression: ports.SuppressionChecker = FakeSuppressionChecker()
    _budget: ports.BudgetGate = FakeBudgetGate(Tariffs([]), SystemClock())
    _rate_limits: ports.RateLimits = FakeRateLimits()
    _review: ports.ReviewApplier = FakeReviewApplier()
    _handler: ports.StepHandler = FakeStepHandler(Step.REGISTRY)
