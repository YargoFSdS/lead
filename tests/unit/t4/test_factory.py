"""Fábrica do PageFetcher real (spec 04, §5 e T4-15): produção, sem transporte."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import cast

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.domain.deps import Deps
from app.providers.fakes import FakeDnsResolver, FakePageFetcher
from app.providers.http.factory import build_page_fetcher
from app.providers.http.ip_policy import IpPolicy
from app.providers.http.safe_fetcher import SafeHttpFetcher
from tests.fixtures.t4.concorrencia import LockingRateLimits


def test_fabrica_devolve_safe_http_fetcher_de_producao(
    settings: Settings, clock: FrozenClock
) -> None:
    dns = FakeDnsResolver()
    rate_limits = LockingRateLimits()

    fetcher = build_page_fetcher(settings, dns=dns, rate_limits=rate_limits, clock=clock)

    assert isinstance(fetcher, SafeHttpFetcher)
    assert fetcher._dns is dns
    assert fetcher._rate_limits is rate_limits
    assert fetcher._settings is settings
    assert fetcher._clock is clock


def test_fabrica_usa_politica_de_ip_de_producao(settings: Settings, clock: FrozenClock) -> None:
    fetcher = build_page_fetcher(
        settings, dns=FakeDnsResolver(), rate_limits=LockingRateLimits(), clock=clock
    )

    assert isinstance(fetcher._ip_policy, IpPolicy)
    assert fetcher._ip_policy == IpPolicy()
    assert fetcher._ip_policy.allow_documentation_ranges is False


def test_fabrica_nao_monta_transporte_de_teste(settings: Settings, clock: FrozenClock) -> None:
    fetcher = build_page_fetcher(
        settings, dns=FakeDnsResolver(), rate_limits=LockingRateLimits(), clock=clock
    )

    assert fetcher._injected_transport is None


def test_construir_com_user_agent_vazio_nao_levanta(clock: FrozenClock) -> None:
    settings = Settings(_env_file=None, crawler_user_agent="")

    fetcher = build_page_fetcher(
        settings, dns=FakeDnsResolver(), rate_limits=LockingRateLimits(), clock=clock
    )

    assert isinstance(fetcher, SafeHttpFetcher)


def test_build_handler_devolve_o_handler_real_de_contacts(settings: Settings) -> None:
    from app.domain.enums import Step
    from app.services.crawling.handler import ContactsStepHandler, build_handler

    # SimpleNamespace em vez da fixture `deps`: ela inicializa o laço de sessão dos testes cedo
    # e muda a ordem em que `asyncio.run` de outros testes o desarma.
    deps = cast(Deps, SimpleNamespace(fetcher=FakePageFetcher(), settings=settings))
    handler = build_handler(deps)

    assert isinstance(handler, ContactsStepHandler)
    assert handler.step is Step.CONTACTS


def test_handler_de_contacts_nao_importa_o_stub() -> None:
    import app.services.crawling.handler as modulo

    assert "_stub" not in Path(modulo.__file__ or "").read_text()
