"""Protocolos dos provedores e serviços (spec 00 §5.4.2).

Nenhum leva ``@runtime_checkable``: a conformidade é verificada pelo mypy.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.usage import Charge
from app.domain.enums import ContactType, Step
from app.domain.models import (
    CandidateDossier,
    CompanyIdentity,
    ContactClassification,
    EmailVerificationResult,
    ExtractedContact,
    FetchedPage,
    HostResolution,
    MatchResult,
    MxResolution,
    ReviewDecisionReport,
    ReviewDecisionRow,
    SearchResult,
    StepContext,
    StepResult,
)


class SearchProvider(Protocol):
    name: str

    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]: ...


class CompanyMatcher(Protocol):
    name: str

    async def match(
        self, company: CompanyIdentity, candidates: list[CandidateDossier]
    ) -> list[MatchResult]: ...


class EmailVerifier(Protocol):
    name: str

    async def verify(self, email: str) -> EmailVerificationResult: ...


class PageFetcher(Protocol):
    async def fetch(self, url: str) -> FetchedPage: ...


class DnsResolver(Protocol):
    async def resolve_host(self, fqdn: str) -> HostResolution: ...

    async def resolve_mx(self, fqdn: str) -> MxResolution: ...


class ContactClassifier(Protocol):
    def classify(self, contact: ExtractedContact) -> ContactClassification: ...


class SuppressionChecker(Protocol):
    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool: ...

    async def filter_suppressed(
        self, items: Sequence[tuple[ContactType, str]]
    ) -> set[tuple[ContactType, str]]: ...


class BudgetGate(Protocol):
    def charge(
        self, *, job_id: UUID | None, provider: str, operation: str, units: int = 1
    ) -> AbstractAsyncContextManager[Charge]: ...

    async def remaining(self, job_id: UUID) -> Decimal: ...


class RateLimits(Protocol):
    def host(self, host: str) -> AbstractAsyncContextManager[None]: ...

    def provider(self, provider: str) -> AbstractAsyncContextManager[None]: ...

    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]: ...

    def defer_provider(self, provider: str, seconds: float) -> None: ...


class ReviewApplier(Protocol):
    async def __call__(
        self, session: AsyncSession, rows: Sequence[ReviewDecisionRow], *, now: datetime
    ) -> ReviewDecisionReport: ...


class StepHandler(Protocol):
    step: Step

    async def handle(self, ctx: StepContext) -> StepResult: ...
