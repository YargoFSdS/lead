from __future__ import annotations

import dataclasses

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.db import create_engine, create_session_factory
from app.domain import ports
from app.domain.deps import Deps

URL = "postgresql+asyncpg://app:localdev@localhost:54321/leads_test"

CAMPOS = [
    "settings", "clock", "session_factory", "tariffs", "search", "matcher",
    "email_verifier", "fetcher", "dns", "classifier", "suppression", "budget",
    "rate_limits", "review_applier",
]  # fmt: skip


def test_deps_campos_na_ordem() -> None:
    assert [f.name for f in dataclasses.fields(Deps)] == CAMPOS


def test_deps_frozen() -> None:
    assert Deps.__dataclass_params__.frozen  # type: ignore[attr-defined]


def test_create_engine_sem_conexao() -> None:
    assert isinstance(create_engine(URL), AsyncEngine)


def test_create_engine_esconde_parametros() -> None:
    assert create_engine(URL).sync_engine.hide_parameters is True


def test_session_factory_expire_on_commit_false() -> None:
    factory = create_session_factory(create_engine(URL))
    assert isinstance(factory, async_sessionmaker)
    assert factory.kw["expire_on_commit"] is False


@pytest.mark.parametrize(
    "nome",
    [
        "SearchProvider", "CompanyMatcher", "EmailVerifier", "PageFetcher", "DnsResolver",
        "ContactClassifier", "SuppressionChecker", "BudgetGate", "RateLimits",
        "ReviewApplier", "StepHandler",
    ],
)  # fmt: skip
def test_protocolos_sem_runtime_checkable(nome: str) -> None:
    proto = getattr(ports, nome)
    assert getattr(proto, "_is_protocol", False)
    assert not getattr(proto, "_is_runtime_protocol", False)
