"""Fixtures dos testes unitários da T4."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from app.core.clock import FrozenClock
from app.core.settings import Settings
from app.providers.fakes import FakeDnsResolver
from app.providers.http.ip_policy import IpPolicy
from app.providers.http.safe_fetcher import SafeHttpFetcher
from tests.fixtures.t4.concorrencia import LockingRateLimits
from tests.fixtures.t4.rede import FakeNet


@pytest.fixture
def net(clock: FrozenClock) -> FakeNet:
    return FakeNet(clock)


@pytest.fixture
def make_fetcher(
    net: FakeNet, clock: FrozenClock, settings: Settings
) -> Callable[..., SafeHttpFetcher]:
    def make(**trocas: Any) -> SafeHttpFetcher:
        args: dict[str, Any] = {
            "dns": FakeDnsResolver(),
            "rate_limits": LockingRateLimits(),
            "settings": settings,
            "clock": clock,
            "ip_policy": IpPolicy(allow_documentation_ranges=True),
            "transport": net.transport(),
        }
        args.update(trocas)
        return SafeHttpFetcher(**args)

    return make
