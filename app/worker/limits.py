"""Limites de taxa (stub da Fase 0; T7 substitui). Spec 00, §5.9."""

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager

from app.core.clock import Clock
from app.core.settings import Settings
from app.domain.constants import (
    DEFAULT_PROVIDER_LIMIT,
    PROVIDER_LIMITS,
    RATE_LIMIT_MAX_HOSTS,
    ProviderLimit,
)
from app.domain.ports import RateLimits
from app.providers.fakes import FakeRateLimits


def build_rate_limits(settings: Settings, *, clock: Clock) -> RateLimits:
    return FakeRateLimits()


class InMemoryRateLimits:
    """Implementa `RateLimits` em memória (R19, R20, R25); a T7 escreve o corpo."""

    def __init__(
        self,
        *,
        clock: Clock,
        provider_limits: Mapping[str, ProviderLimit] = PROVIDER_LIMITS,
        default_limit: ProviderLimit = DEFAULT_PROVIDER_LIMIT,
        max_hosts: int = RATE_LIMIT_MAX_HOSTS,
    ) -> None:
        self._clock = clock
        self._provider_limits = provider_limits
        self._default_limit = default_limit
        self._max_hosts = max_hosts

    def host(self, host: str) -> AbstractAsyncContextManager[None]:
        raise NotImplementedError("T7: InMemoryRateLimits.host")

    def provider(self, provider: str) -> AbstractAsyncContextManager[None]:
        raise NotImplementedError("T7: InMemoryRateLimits.provider")

    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]:
        raise NotImplementedError("T7: InMemoryRateLimits.exclusive")

    def defer_provider(self, provider: str, seconds: float) -> None:
        raise NotImplementedError("T7: InMemoryRateLimits.defer_provider")
