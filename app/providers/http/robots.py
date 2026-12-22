"""R13: interpretação do robots.txt e cache em memória."""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Literal
from urllib.parse import unquote, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from app.providers.http.url_guard import remove_dot_segments

ROBOTS_MAX_BYTES: Final = 512_000
ROBOTS_CACHE_SECONDS: Final = 3_600
ROBOTS_UNAVAILABLE_CACHE_SECONDS: Final = 60
ROBOTS_CACHE_MAX_ORIGINS: Final = 2_048

_NUMBER_RE: Final = re.compile(r"[0-9]{1,9}")
_SLASHES_RE: Final = re.compile(r"/{2,}")


def product_token(user_agent: str) -> str:
    """Texto antes da primeira "/" ou do primeiro espaço."""
    stripped = user_agent.strip()
    for index, char in enumerate(stripped):
        if char == "/" or char.isspace():
            return stripped[:index]
    return stripped


@dataclass(frozen=True, slots=True)
class RobotsPolicy:
    status: Literal["OK", "ABSENT", "FORBIDDEN", "UNAVAILABLE"]
    crawl_delay: float
    parser: RobotFileParser | None = field(default=None, repr=False, compare=False)
    agent: str = field(default="*", repr=False, compare=False)

    def allows(self, url: str) -> bool:
        if self.status == "ABSENT":
            return True
        if self.status == "OK" and self.parser is not None:
            try:
                parts = urlsplit(url)
                path = _SLASHES_RE.sub("/", parts.path)
                # forma "como o servidor veria": sem ";param" e com dot-segments resolvidos
                bare = "/".join(seg.split(";", 1)[0] for seg in path.split("/"))
                seen = remove_dot_segments(bare if bare.startswith("/") else "/" + bare)
                return all(
                    self.parser.can_fetch(self.agent, urlunsplit(parts._replace(path=candidate)))
                    for candidate in (path, seen)
                )
            except ValueError:
                return False
        return False


def _is_html(content_type: str | None) -> bool:
    if content_type is None:
        return False
    mime = content_type.split(";", 1)[0].strip().lower()
    return mime in {"text/html", "application/xhtml+xml"}


def _numeric_line_ok(key: str, value: str) -> bool:
    """O parser do CPython faz int() em str.isdigit() (aceita "²"): só ASCII curto passa."""
    if key == "crawl-delay":
        return _NUMBER_RE.fullmatch(value.strip()) is not None
    parts = value.split("/")
    return len(parts) == 2 and all(_NUMBER_RE.fullmatch(p.strip()) for p in parts)


def _sanitized_lines(text: str) -> list[str]:
    kept: list[str] = []
    for line in text.splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        name = key.strip().lower()
        if (
            sep
            and name in ("crawl-delay", "request-rate")
            and not _numeric_line_ok(name, unquote(value.strip()))
        ):
            continue
        kept.append(line)
    return kept


def policy_from_response(
    *, http_status: int, content_type: str | None, text: str, agent: str
) -> RobotsPolicy:
    if 200 <= http_status < 300:
        if not text.strip() or _is_html(content_type):
            return RobotsPolicy("ABSENT", 0.0)
        parser = RobotFileParser()
        try:
            parser.parse(_sanitized_lines(text))
            raw = parser.crawl_delay(agent)
            delay = float(raw) if raw is not None else 0.0
        except (TypeError, ValueError):
            delay = 0.0
        except Exception:  # nunca propaga: a mensagem pode trazer trecho do robots.txt
            return unavailable()
        return RobotsPolicy("OK", delay, parser, agent)
    if http_status in (401, 403):
        return RobotsPolicy("FORBIDDEN", 0.0)
    if http_status == 429 or http_status >= 500:
        return unavailable()
    return RobotsPolicy("ABSENT", 0.0)


def unavailable() -> RobotsPolicy:
    return RobotsPolicy("UNAVAILABLE", 0.0)


class RobotsCache:
    def __init__(self, *, max_origins: int = ROBOTS_CACHE_MAX_ORIGINS) -> None:
        self._max = max_origins
        self._items: OrderedDict[str, tuple[RobotsPolicy, datetime]] = OrderedDict()

    def get(self, origin: str, *, now: datetime) -> RobotsPolicy | None:
        item = self._items.get(origin)
        if item is None:
            return None
        policy, expires = item
        if now >= expires:
            del self._items[origin]
            return None
        return policy

    def put(self, origin: str, policy: RobotsPolicy, *, now: datetime) -> None:
        seconds = (
            ROBOTS_UNAVAILABLE_CACHE_SECONDS
            if policy.status == "UNAVAILABLE"
            else ROBOTS_CACHE_SECONDS
        )
        self._items.pop(origin, None)
        self._items[origin] = (policy, now + timedelta(seconds=seconds))
        while len(self._items) > self._max:
            self._items.popitem(last=False)
