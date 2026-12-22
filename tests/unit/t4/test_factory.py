"""Fábrica do PageFetcher real (spec 04, §5 e T4-15): produção, sem transporte."""

from __future__ import annotations

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.providers.fakes import FakeDnsResolver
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

    assert fetcher._transport is None


def test_construir_com_user_agent_vazio_nao_levanta(clock: FrozenClock) -> None:
    settings = Settings(_env_file=None, crawler_user_agent="")

    fetcher = build_page_fetcher(
        settings, dns=FakeDnsResolver(), rate_limits=LockingRateLimits(), clock=clock
    )

    assert isinstance(fetcher, SafeHttpFetcher)
