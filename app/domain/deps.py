"""Contêiner único de dependências (spec 00 §5.5)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.settings import Settings
from app.core.tariffs import Tariffs
from app.domain.ports import (
    BudgetGate,
    CompanyMatcher,
    ContactClassifier,
    DnsResolver,
    EmailVerifier,
    PageFetcher,
    RateLimits,
    ReviewApplier,
    SearchProvider,
    SuppressionChecker,
)


@dataclass(frozen=True, slots=True)
class Deps:
    settings: Settings
    clock: Clock
    session_factory: async_sessionmaker[AsyncSession]
    tariffs: Tariffs
    search: SearchProvider
    matcher: CompanyMatcher
    email_verifier: EmailVerifier
    fetcher: PageFetcher
    dns: DnsResolver
    classifier: ContactClassifier
    suppression: SuppressionChecker
    budget: BudgetGate
    rate_limits: RateLimits
    review_applier: ReviewApplier
