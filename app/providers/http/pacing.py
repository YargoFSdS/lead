"""R14: ritmo por host."""

from __future__ import annotations

from datetime import datetime
from typing import Final

MIN_HOST_DELAY_SECONDS: Final = 1.0
MAX_CRAWL_DELAY_SECONDS: Final = 10.0


def exceeds_ceiling(crawl_delay: float) -> bool:
    return crawl_delay > MAX_CRAWL_DELAY_SECONDS


class HostPacer:
    def __init__(self, *, max_hosts: int = 2048) -> None:
        self._max_hosts = max_hosts
        self._last: dict[str, datetime] = {}

    def wait_seconds(self, host: str, crawl_delay: float, *, now: datetime) -> float:
        ultimo = self._last.get(host)
        if ultimo is None:
            return 0.0
        pausa = max(MIN_HOST_DELAY_SECONDS, min(crawl_delay, MAX_CRAWL_DELAY_SECONDS))
        decorrido = (now - ultimo).total_seconds()
        return max(pausa - decorrido, 0.0)

    def mark(self, host: str, *, now: datetime) -> None:
        self._last.pop(host, None)
        self._last[host] = now
        while len(self._last) > self._max_hosts:
            del self._last[next(iter(self._last))]
