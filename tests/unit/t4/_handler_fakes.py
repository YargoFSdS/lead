"""Substitutos do handler da etapa CONTACTS (T4-39): sem banco, sem rede.

Todos anotam o que acontece numa lista única de eventos, para os testes provarem a ordem
(exclusão, releitura, transações, crawl, gravação).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Self
from uuid import UUID, uuid4

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.services.crawling.crawler import CrawlResult, CrawlStatus
from app.services.crawling.queries import DomainTarget, Eligible

Events = list[tuple[Any, ...]]


class FakeTx:
    def __init__(self, events: Events, state: Recorder) -> None:
        self._events = events
        self._state = state

    async def __aenter__(self) -> Self:
        self._state.open_tx += 1
        self._events.append(("tx_open",))
        return self

    async def __aexit__(self, *exc: object) -> None:
        self._state.open_tx -= 1
        self._events.append(("tx_close",))


class FakeSession:
    def __init__(self, events: Events, state: Recorder) -> None:
        self._events = events
        self._state = state

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def begin(self) -> FakeTx:
        return FakeTx(self._events, self._state)


class Recorder:
    """Eventos e contagem de transações abertas."""

    def __init__(self) -> None:
        self.events: Events = []
        self.open_tx = 0

    def session_factory(self) -> FakeSession:
        return FakeSession(self.events, self)

    @asynccontextmanager
    async def exclusive(self, key: str) -> AsyncIterator[None]:
        self.events.append(("exclusive", key))
        assert self.open_tx == 0, "exclusive nunca dentro de transação aberta"
        try:
            yield
        finally:
            self.events.append(("exclusive_end", key))


def result(
    status: CrawlStatus = CrawlStatus.CRAWLED,
    *,
    needs_js: bool = False,
    retry_after_seconds: float | None = None,
    counters: dict[str, int] | None = None,
) -> CrawlResult:
    return CrawlResult(
        status=status,
        pages=(),
        needs_js=needs_js,
        counters=counters or {},
        retry_after_seconds=retry_after_seconds,
    )


class FakeCrawler:
    """Devolve `CrawlResult` prontos (ou levanta) por fqdn; confere que não há transação aberta."""

    def __init__(self, recorder: Recorder, plan: dict[str, CrawlResult | BaseException]) -> None:
        self._rec = recorder
        self._plan = plan
        self.calls: list[str] = []

    async def crawl(self, fqdn: str, **_: Any) -> CrawlResult:
        assert self._rec.open_tx == 0, "nenhuma transação aberta durante o crawl"
        self.calls.append(fqdn)
        self._rec.events.append(("crawl", fqdn))
        outcome = self._plan[fqdn]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def make_queries(
    recorder: Recorder,
    targets: tuple[DomainTarget, ...],
    *,
    confirmed: int | None = None,
    crawled_at: dict[UUID, datetime | None] | None = None,
) -> SimpleNamespace:
    crawled = crawled_at or {}
    total = len(targets) if confirmed is None else confirmed

    async def eligible_domains(session: Any, company_id: UUID, *, limit: int) -> Eligible:
        recorder.events.append(("eligible", limit))
        return Eligible(confirmed=total, targets=targets[:limit])

    async def get_crawled_at(session: Any, domain_id: UUID) -> datetime | None:
        recorder.events.append(("get_crawled_at", domain_id))
        return crawled.get(domain_id)

    return SimpleNamespace(eligible_domains=eligible_domains, get_crawled_at=get_crawled_at)


def make_domains_repo(recorder: Recorder) -> SimpleNamespace:
    async def mark_needs_js(session: Any, domain_id: UUID) -> None:
        recorder.events.append(("mark_needs_js", domain_id))

    async def mark_crawled(session: Any, domain_id: UUID, *, now: datetime) -> None:
        recorder.events.append(("mark_crawled", domain_id, now))

    return SimpleNamespace(mark_needs_js=mark_needs_js, mark_crawled=mark_crawled)


def target(fqdn: str) -> DomainTarget:
    return DomainTarget(domain_id=uuid4(), fqdn=fqdn)


def make_deps(recorder: Recorder, clock: FrozenClock, settings: Settings) -> Any:
    return SimpleNamespace(
        settings=settings,
        clock=clock,
        session_factory=recorder.session_factory,
        rate_limits=SimpleNamespace(exclusive=recorder.exclusive),
        fetcher=SimpleNamespace(),
    )
