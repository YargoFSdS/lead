"""Dublê de RateLimits da T6: exclusão real por chave em `exclusive` (spec 06, §9).

Só para testes. O `FakeRateLimits` da Fase 0 não bloqueia; a T7 dá a exclusão de verdade.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from app.providers.fakes import FakeRateLimits


class LockingRateLimits(FakeRateLimits):
    def __init__(self) -> None:
        super().__init__()
        self._locks: dict[str, asyncio.Lock] = {}

    def exclusive(self, key: str) -> AbstractAsyncContextManager[None]:
        return self._exclusive(key)

    @asynccontextmanager
    async def _exclusive(self, key: str) -> AsyncIterator[None]:
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock, self._block("exclusive", key):
            yield
