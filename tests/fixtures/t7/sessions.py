"""Fábrica de sessão serial: uma sessão por vez (spec 07, plano T7)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any


class SerialSessionFactory:
    """Embrulha a fábrica de sessão do teste: as sessões dividem uma conexão e não se sobrepõem."""

    def __init__(self, inner: Callable[[], AbstractAsyncContextManager[Any]]) -> None:
        self._inner = inner
        self._lock = asyncio.Lock()

    def __call__(self) -> AbstractAsyncContextManager[Any]:
        return self._open()

    @asynccontextmanager
    async def _open(self) -> AsyncIterator[Any]:
        async with self._lock, self._inner() as session:
            yield session
