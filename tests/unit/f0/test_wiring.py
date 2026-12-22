"""Composição de dependências e handlers (spec 00, §5.10; R27). Sem rede nem banco."""

from __future__ import annotations

import pytest

from app.core.errors import ConfigError
from app.core.settings import Settings
from app.domain.enums import Step
from app.domain.ports import StepHandler
from app.providers.fakes import FakeCompanyMatcher, FakeEmailVerifier, FakeSearchProvider
from app.services._stub import PassThroughHandler
from app.wiring import build_deps, build_handlers


def test_build_deps_sem_chaves_usa_fakes() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    deps = build_deps(settings)
    assert deps.settings is settings
    assert isinstance(deps.search, FakeSearchProvider)
    assert isinstance(deps.matcher, FakeCompanyMatcher)
    assert isinstance(deps.email_verifier, FakeEmailVerifier)


def test_build_deps_nao_abre_conexao() -> None:
    # o socket é bloqueado em todo teste unitário: qualquer conexão levantaria SocketBlockedError
    deps = build_deps(Settings(_env_file=None))  # type: ignore[call-arg]
    assert deps.session_factory is not None


def test_build_deps_uma_instancia_por_dependencia() -> None:
    deps = build_deps(Settings(_env_file=None))  # type: ignore[call-arg]
    assert deps.budget is not None
    assert deps.rate_limits is not None
    assert deps.fetcher is not None


def test_build_handlers_tem_seis_etapas() -> None:
    deps = build_deps(Settings(_env_file=None))  # type: ignore[call-arg]
    handlers = build_handlers(deps)
    assert set(handlers) == {
        Step.REGISTRY,
        Step.DOMAIN_FREE,
        Step.DOMAIN_PAID,
        Step.CONTACTS,
        Step.VALIDATE_FREE,
        Step.VALIDATE_PAID,
    }
    assert all(handler.step == step for step, handler in handlers.items())


def test_build_handlers_recusa_handler_de_outra_etapa(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.wiring as wiring

    def errado(deps: object) -> StepHandler:
        return PassThroughHandler(Step.CONTACTS)

    monkeypatch.setattr(wiring.domain_free_handler, "build_handler", errado)
    deps = build_deps(Settings(_env_file=None))  # type: ignore[call-arg]
    with pytest.raises(ConfigError) as info:
        build_handlers(deps)
    assert info.value.code == "CONFIG_HANDLER_MISMATCH"
