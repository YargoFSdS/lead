"""Substitutos do handler da etapa CONTACTS (T4-39): sem banco, sem rede.

Todos anotam o que acontece numa lista única de eventos, para os testes provarem a ordem
(exclusão, releitura, transações, crawl, gravação).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, Self
from uuid import UUID, uuid4

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.enums import ContactType, Department, EvidenceSourceType, PageKind
from app.domain.models import ContactClassification, ExtractedContact
from app.services.contact_extraction.extractor import SiteContact
from app.services.crawling.crawler import CrawledPage, CrawlResult, CrawlStatus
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


class FakeSavepoint:
    """`begin_nested()`: anota abertura e, na saída, `sp_release` ou `sp_rollback`."""

    def __init__(self, events: Events) -> None:
        self._events = events

    async def __aenter__(self) -> Self:
        self._events.append(("sp_open",))
        return self

    async def __aexit__(self, exc_type: object, *exc: object) -> None:
        self._events.append(("sp_rollback",) if exc_type else ("sp_release",))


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

    def begin_nested(self) -> FakeSavepoint:
        return FakeSavepoint(self._events)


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
    pages: tuple[CrawledPage, ...] = (),
) -> CrawlResult:
    return CrawlResult(
        status=status,
        pages=pages,
        needs_js=needs_js,
        counters=counters or {},
        retry_after_seconds=retry_after_seconds,
    )


class FakeCrawler:
    """Devolve `CrawlResult` prontos (ou levanta) por fqdn; confere que não há transação aberta."""

    def __init__(
        self,
        recorder: Recorder,
        plan: dict[str, CrawlResult | BaseException],
        *,
        clock: FrozenClock | None = None,
        takes: float = 0.0,
    ) -> None:
        self._rec = recorder
        self._plan = plan
        self._clock = clock
        self._takes = takes  # segundos que cada crawl consome do relógio falso
        self.calls: list[str] = []

    async def crawl(self, fqdn: str, **_: Any) -> CrawlResult:
        assert self._rec.open_tx == 0, "nenhuma transação aberta durante o crawl"
        self.calls.append(fqdn)
        self._rec.events.append(("crawl", fqdn))
        if self._clock is not None and self._takes:
            self._clock.advance(self._takes)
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
    existing: set[tuple[ContactType, str]] | None = None,
) -> SimpleNamespace:
    crawled = crawled_at or {}
    total = len(targets) if confirmed is None else confirmed

    async def eligible_domains(session: Any, company_id: UUID, *, limit: int) -> Eligible:
        recorder.events.append(("eligible", limit))
        return Eligible(confirmed=total, targets=targets[:limit])

    async def get_crawled_at(session: Any, domain_id: UUID) -> datetime | None:
        recorder.events.append(("get_crawled_at", domain_id))
        return crawled.get(domain_id)

    async def site_contact_keys(session: Any, domain_id: UUID) -> set[tuple[ContactType, str]]:
        recorder.events.append(("site_contact_keys", domain_id))
        return set(existing or ())

    return SimpleNamespace(
        eligible_domains=eligible_domains,
        get_crawled_at=get_crawled_at,
        site_contact_keys=site_contact_keys,
    )


def make_domains_repo(recorder: Recorder) -> SimpleNamespace:
    async def mark_needs_js(session: Any, domain_id: UUID) -> None:
        recorder.events.append(("mark_needs_js", domain_id))

    async def mark_crawled(session: Any, domain_id: UUID, *, now: datetime) -> None:
        recorder.events.append(("mark_crawled", domain_id, now))

    return SimpleNamespace(mark_needs_js=mark_needs_js, mark_crawled=mark_crawled)


def target(fqdn: str) -> DomainTarget:
    return DomainTarget(domain_id=uuid4(), fqdn=fqdn)


def make_deps(
    recorder: Recorder,
    clock: FrozenClock,
    settings: Settings,
    *,
    suppression: Any = None,
    classifier: Any = None,
) -> Any:
    return SimpleNamespace(
        suppression=suppression,
        classifier=classifier,
        settings=settings,
        clock=clock,
        session_factory=recorder.session_factory,
        rate_limits=SimpleNamespace(exclusive=recorder.exclusive),
        fetcher=SimpleNamespace(),
    )


class FakeSuppression:
    """Valores suprimidos; anota cada consulta em `events` (ordem e ausência de transação)."""

    def __init__(self, recorder: Recorder, values: set[str] | None = None) -> None:
        self._rec = recorder
        self._values = values or set()

    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool:
        assert self._rec.open_tx == 0, "supressão fora de transação"
        self._rec.events.append(("is_suppressed", contact_type, normalized_value))
        return normalized_value in self._values


class FakeClassifier:
    """Departamento por valor; `boom` = valores que levantam."""

    def __init__(
        self,
        recorder: Recorder,
        by_value: dict[str, ContactClassification] | None = None,
        boom: set[str] | None = None,
    ) -> None:
        self._rec = recorder
        self._by_value = by_value or {}
        self._boom = boom or set()
        self.received: list[ExtractedContact] = []

    def classify(self, contact: ExtractedContact) -> ContactClassification:
        assert self._rec.open_tx == 0, "classificação fora de transação"
        self.received.append(contact)
        self._rec.events.append(("classify", contact.normalized_value))
        if contact.normalized_value in self._boom:
            raise RuntimeError(f"falha com {contact.normalized_value}")
        return self._by_value.get(
            contact.normalized_value,
            ContactClassification(department=Department.UNKNOWN, confidence=0.0),
        )


def make_evidence_repo(recorder: Recorder) -> SimpleNamespace:
    calls: list[tuple[Any, datetime]] = []

    async def add_evidence(session: Any, data: Any, *, now: datetime) -> UUID:
        recorder.events.append(("add_evidence", data.source_url, data.excerpt, now))
        calls.append((data, now))
        return uuid4()

    return SimpleNamespace(add_evidence=add_evidence, calls=calls)


def make_contacts_repo(recorder: Recorder, *, none_for: set[str] | None = None) -> SimpleNamespace:
    calls: list[tuple[Any, bytes, datetime]] = []

    async def upsert_contact(
        session: Any, data: Any, *, pepper: bytes, now: datetime
    ) -> UUID | None:
        recorder.events.append(("upsert_contact", data.normalized_value, now))
        calls.append((data, pepper, now))
        return None if data.normalized_value in (none_for or set()) else uuid4()

    return SimpleNamespace(upsert_contact=upsert_contact, calls=calls)


def page(url: str, kind: PageKind = PageKind.HOME, at: datetime | None = None) -> CrawledPage:
    return CrawledPage(
        url=url,
        kind=kind,
        html="<html></html>",
        fetched_at=at or datetime(2026, 12, 22, tzinfo=UTC),
    )


def site_contact(
    value: str,
    *,
    type: ContactType = ContactType.EMAIL,
    url: str = "https://a.example/",
    source: EvidenceSourceType = EvidenceSourceType.PAGE_TEXT,
    excerpt: str = "fale conosco",
    personal: bool = False,
    deobfuscated: bool = False,
) -> SiteContact:
    contact = ExtractedContact(
        type=type,
        normalized_value=value,
        page_url=url,
        page_kind=PageKind.HOME,
        source_type=source,
        looks_personal=personal,
        deobfuscated=deobfuscated,
    )
    return SiteContact(
        contact=contact, captured_at=datetime(2026, 12, 22, tzinfo=UTC), excerpt=excerpt
    )
