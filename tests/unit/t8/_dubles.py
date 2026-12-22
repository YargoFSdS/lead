"""Dublês sem banco para os testes unitários da T8 (plano T8-01, spec 08 §8).

Nenhum dublê aceita SQL: quem precisa de banco usa `tests/acceptance/t8/`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any

from app.core.clock import FrozenClock
from app.core.db import create_engine, create_session_factory
from app.core.settings import Settings
from app.core.tariffs import load_tariffs
from app.domain.deps import Deps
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
    FakeSuppressionChecker,
)

ROOT = Path(__file__).resolve().parents[3]
URL = "postgresql+asyncpg://app:localdev@localhost:54321/leads_t8_test"
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


class _FakeTransaction:
    def __init__(self, session: FakeSession) -> None:
        self._session = session

    async def __aenter__(self) -> _FakeTransaction:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc_type is None:
            self._session.committed += 1
        else:
            self._session.rolled_back += 1


class FakeSession:
    """Sessão sem banco: conta commit e rollback, não executa nada."""

    def __init__(self) -> None:
        self.committed = 0
        self.rolled_back = 0

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    def begin(self) -> _FakeTransaction:
        return _FakeTransaction(self)

    async def execute(self, *args: Any, **kwargs: Any) -> None:
        raise AssertionError("FakeSession não aceita SQL")


class FakeSessionFactory:
    """Chamável que devolve `FakeSession` e guarda cada uma em `sessions`."""

    def __init__(self) -> None:
        self.sessions: list[FakeSession] = []

    def __call__(self) -> FakeSession:
        session = FakeSession()
        self.sessions.append(session)
        return session


def make_deps(
    *,
    settings: Settings | None = None,
    session_factory: Any = None,
    suppression: Any = None,
) -> Deps:
    """`Deps` com relógio congelado e todos os provedores fakes (modelo: `_deps()` da Fase 0)."""
    clock = FrozenClock(NOW)
    tariffs = load_tariffs(ROOT / "tests" / "fixtures" / "f0" / "tariffs_teste.toml")
    if session_factory is None:
        session_factory = create_session_factory(create_engine(URL))
    return Deps(
        settings=settings if settings is not None else Settings(_env_file=None),
        clock=clock,
        session_factory=session_factory,
        tariffs=tariffs,
        search=FakeSearchProvider(),
        matcher=FakeCompanyMatcher(),
        email_verifier=FakeEmailVerifier(),
        fetcher=FakePageFetcher(),
        dns=FakeDnsResolver(),
        classifier=FakeContactClassifier(),
        suppression=suppression if suppression is not None else FakeSuppressionChecker(),
        budget=FakeBudgetGate(tariffs, clock),
        rate_limits=FakeRateLimits(),
        review_applier=FakeReviewApplier(),
    )
