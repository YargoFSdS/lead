"""Relógio injetável (spec 00 §5.1.2, R11)."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...  # sempre com tzinfo=UTC

    def monotonic(self) -> float: ...  # segundos; só para medir intervalos

    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class FrozenClock:
    """Relógio de teste. Não avança sozinho."""

    slept: list[float]

    def __init__(self, start: datetime) -> None:
        if start.tzinfo is None:
            raise ValueError("start precisa ter tzinfo")
        self._now = start.astimezone(UTC)
        self._monotonic = 0.0
        self.slept = []

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, delta: timedelta | float) -> None:
        td = delta if isinstance(delta, timedelta) else timedelta(seconds=delta)
        if td < timedelta(0):
            raise ValueError("delta não pode ser negativo")
        self._now += td
        self._monotonic += td.total_seconds()

    def set(self, moment: datetime) -> None:
        if moment.tzinfo is None:
            raise ValueError("moment precisa ter tzinfo")
        self._now = moment.astimezone(UTC)

    async def sleep(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("seconds não pode ser negativo")
        self.slept.append(seconds)
        self.advance(seconds)
