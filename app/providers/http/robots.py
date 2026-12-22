"""R13: interpretação do robots.txt e cache em memória."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Literal
from urllib.robotparser import RobotFileParser

ROBOTS_MAX_BYTES: Final = 512_000
ROBOTS_CACHE_SECONDS: Final = 3_600
ROBOTS_UNAVAILABLE_CACHE_SECONDS: Final = 60
ROBOTS_CACHE_MAX_ORIGINS: Final = 2_048


def product_token(user_agent: str) -> str:
    raise NotImplementedError("T4: product_token")


@dataclass(frozen=True, slots=True)
class RobotsPolicy:
    status: Literal["OK", "ABSENT", "FORBIDDEN", "UNAVAILABLE"]
    crawl_delay: float
    parser: RobotFileParser | None = field(default=None, repr=False, compare=False)
    agent: str = field(default="*", repr=False, compare=False)

    def allows(self, url: str) -> bool:
        raise NotImplementedError("T4: RobotsPolicy.allows")


def policy_from_response(
    *, http_status: int, content_type: str | None, text: str, agent: str
) -> RobotsPolicy:
    raise NotImplementedError("T4: policy_from_response")


def unavailable() -> RobotsPolicy:
    raise NotImplementedError("T4: unavailable")


class RobotsCache:
    def get(self, origin: str, *, now: datetime) -> RobotsPolicy | None:
        raise NotImplementedError("T4: RobotsCache.get")

    def put(self, origin: str, policy: RobotsPolicy, *, now: datetime) -> None:
        raise NotImplementedError("T4: RobotsCache.put")
