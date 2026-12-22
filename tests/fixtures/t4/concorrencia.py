"""Limites de taxa com exclusão de verdade (T4)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from types import TracebackType
from typing import Any

from app.core.clock import FrozenClock
from app.providers.fakes import FakeRateLimits


class LockingRateLimits(FakeRateLimits):
    """Como FakeRateLimits, mas bloqueia: um asyncio.Lock por (tipo, chave)."""

    def _init_state(self) -> None:
        super()._init_state()
        self._locks: dict[tuple[str, str], asyncio.Lock] = {}

    @asynccontextmanager
    async def _block(self, kind: str, key: str) -> AsyncIterator[None]:
        lock = self._locks.setdefault((kind, key), asyncio.Lock())
        async with lock, super()._block(kind, key):
            yield


class QuietSleepClock:
    """Relógio do fetcher nos cenários da etapa: `sleep` anota a pausa e não avança (DP3)."""

    def __init__(self, base: FrozenClock) -> None:
        self._base = base
        self.slept: list[float] = []

    def now(self) -> datetime:
        return self._base.now()

    def monotonic(self) -> float:
        return self._base.monotonic()

    async def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("seconds não pode ser negativo")
        self.slept.append(seconds)


class _SerializedSession:
    """Gerenciador de uma sessão: pega a trava única e entra na sessão real."""

    def __init__(self, owner: SerializedSessions) -> None:
        self._owner = owner
        self._inner: Any = None

    async def __aenter__(self) -> Any:
        await self._owner.lock.acquire()
        try:
            self._inner = self._owner.factory()
            return await self._inner.__aenter__()
        except BaseException:
            self._owner.lock.release()
            raise

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            await self._inner.__aexit__(exc_type, exc, tb)  # fecha a sessão
        finally:
            self._owner.lock.release()


class SerializedSessions:
    """Fábrica de sessões que nunca deixa duas abertas ao mesmo tempo (DP2).

    As sessões de teste dividem uma só conexão; duas operações simultâneas nela quebram.
    """

    def __init__(self, factory: Callable[[], Any]) -> None:
        self.factory = factory
        self.lock = asyncio.Lock()

    def __call__(self) -> _SerializedSession:
        return _SerializedSession(self)
