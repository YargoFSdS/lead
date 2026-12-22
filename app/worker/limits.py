"""Limites de taxa (stub da Fase 0; T7 substitui). Spec 00, §5.9."""

import asyncio
import math
from collections import OrderedDict
from collections.abc import AsyncIterator, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field

from app.core.clock import Clock
from app.core.logging import get_logger
from app.core.settings import Settings
from app.domain.constants import (
    DEFAULT_PROVIDER_LIMIT,
    PROVIDER_LIMITS,
    RATE_LIMIT_MAX_HOSTS,
    RETRY_AFTER_MAX_SECONDS,
    ProviderLimit,
)
from app.domain.ports import RateLimits
from app.providers.fakes import FakeRateLimits

logger = get_logger(__name__)
_EPSILON = 1e-9


def build_rate_limits(settings: Settings, *, clock: Clock) -> RateLimits:
    return FakeRateLimits()


@dataclass
class _Slot:
    """Trava e número de interessados (dono mais fila) de um host ou chave."""

    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    interested: int = 0


@dataclass
class _ProviderState:
    """Semáforo, balde de tokens e adiamento de um provedor (R20)."""

    semaphore: asyncio.Semaphore
    tokens: float
    last: float
    defer_until: float = 0.0
    gate: asyncio.Lock = field(default_factory=asyncio.Lock)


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
        self._hosts: OrderedDict[str, _Slot] = OrderedDict()
        self._exclusive: dict[str, _Slot] = {}
        self._providers: dict[str, _ProviderState] = {}

    def _evict_hosts(self) -> None:
        """Remove, do mais antigo ao mais novo, só entradas sem dono e sem fila."""
        if len(self._hosts) <= self._max_hosts:
            return
        for key in list(self._hosts):
            if len(self._hosts) <= self._max_hosts:
                break
            if self._hosts[key].interested == 0:
                del self._hosts[key]

    @asynccontextmanager
    async def _host(self, host: str) -> AsyncIterator[None]:
        key = host.strip().lower().rstrip(".")
        slot = self._hosts.get(key)
        if slot is None:
            slot = self._hosts[key] = _Slot()
        else:
            self._hosts.move_to_end(key)
        slot.interested += 1
        try:
            self._evict_hosts()
            async with slot.lock:
                yield
        finally:
            slot.interested -= 1
            self._evict_hosts()

    def host(self, host: str) -> AbstractAsyncContextManager[None]:
        return self._host(host)

    @asynccontextmanager
    async def _exclusive_cm(self, key: str) -> AsyncIterator[None]:
        slot = self._exclusive.get(key)
        if slot is None:
            slot = self._exclusive[key] = _Slot()
        slot.interested += 1
        try:
            async with slot.lock:
                yield
        finally:
            slot.interested -= 1
            if slot.interested == 0 and self._exclusive.get(key) is slot:
                del self._exclusive[key]

    def _limit_for(self, provider: str) -> ProviderLimit:
        return self._provider_limits.get(provider, self._default_limit)

    def _state_for(self, provider: str) -> _ProviderState:
        state = self._providers.get(provider)
        if state is None:
            limit = self._limit_for(provider)
            state = self._providers[provider] = _ProviderState(
                semaphore=asyncio.Semaphore(max(1, limit.max_concurrency)),
                tokens=float(limit.burst),
                last=self._clock.monotonic(),
            )
        return state

    async def _take_token(self, provider: str, state: _ProviderState) -> None:
        """Espera adiamento e token; recalcula o balde depois de cada sleep."""
        limit = self._limit_for(provider)
        burst = float(max(1, limit.burst))
        rate = limit.rate_per_second
        async with state.gate:
            while True:
                now = self._clock.monotonic()
                state.tokens = min(burst, state.tokens + (now - state.last) * rate)
                state.last = now
                wait = state.defer_until - now
                if wait <= 0:
                    if state.tokens >= 1.0 - _EPSILON:
                        state.tokens = max(0.0, state.tokens - 1.0)
                        return
                    wait = (1.0 - state.tokens) / rate
                await self._clock.sleep(wait)

    @asynccontextmanager
    async def _provider_cm(self, provider: str) -> AsyncIterator[None]:
        state = self._state_for(provider)
        async with state.semaphore:
            await self._take_token(provider, state)
            yield

    def provider(self, provider: str) -> AbstractAsyncContextManager[None]:
        return self._provider_cm(provider)

    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]:
        return self._exclusive_cm(key)

    def defer_provider(self, provider: str, seconds: float) -> None:
        if not math.isfinite(seconds) or seconds <= 0:
            return
        capped = min(seconds, RETRY_AFTER_MAX_SECONDS)
        state = self._state_for(provider)
        state.defer_until = max(state.defer_until, self._clock.monotonic() + capped)
        logger.warning("ratelimit.deferred", extra={"provider": provider, "seconds": capped})
