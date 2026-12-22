"""R14: ritmo por host."""

from __future__ import annotations

from datetime import datetime
from typing import Final

MIN_HOST_DELAY_SECONDS: Final = 1.0
MAX_CRAWL_DELAY_SECONDS: Final = 10.0


def exceeds_ceiling(crawl_delay: float) -> bool:
    raise NotImplementedError("T4: exceeds_ceiling")


class HostPacer:
    def __init__(self, *, max_hosts: int = 2048) -> None:
        self._max_hosts = max_hosts

    def wait_seconds(self, host: str, crawl_delay: float, *, now: datetime) -> float:
        raise NotImplementedError("T4: HostPacer.wait_seconds")

    def mark(self, host: str, *, now: datetime) -> None:
        raise NotImplementedError("T4: HostPacer.mark")
