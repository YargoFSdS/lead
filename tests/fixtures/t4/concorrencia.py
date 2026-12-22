"""Limites de taxa com exclusão de verdade (T4)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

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
