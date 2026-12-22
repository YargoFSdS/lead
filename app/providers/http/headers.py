"""R9-R10: cabeçalhos da requisição e Retry-After."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Final

from app.core.errors import ConfigError

RETRY_AFTER_MAX_SECONDS: Final = 3600.0

_PRINTABLE_ASCII_RE: Final = re.compile(r"[\x20-\x7e]+")
_DELTA_SECONDS_RE: Final = re.compile(r"[0-9]+")
_PAGE_ACCEPT: Final = "text/html,application/xhtml+xml;q=0.9"
_ROBOTS_ACCEPT: Final = "text/plain,*/*;q=0.1"


def validate_user_agent(user_agent: str) -> str:
    if (
        not user_agent.strip()
        or user_agent != user_agent.strip(" ")
        or _PRINTABLE_ASCII_RE.fullmatch(user_agent) is None
    ):
        raise ConfigError("", error_code="FETCH_USER_AGENT_NOT_CONFIGURED")
    return user_agent


def request_headers(user_agent: str, host: str, *, robots: bool) -> dict[str, str]:
    return {
        "Host": host,
        "User-Agent": user_agent,
        "Accept": _ROBOTS_ACCEPT if robots else _PAGE_ACCEPT,
        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.5",
        "Accept-Encoding": "gzip",
        "Connection": "close",
    }


def parse_retry_after(value: str | None, *, now: datetime) -> float | None:
    if value is None:
        return None
    texto = value.strip()
    if not texto:
        return None
    if _DELTA_SECONDS_RE.fullmatch(texto):
        return min(float(texto), RETRY_AFTER_MAX_SECONDS)
    try:
        quando = parsedate_to_datetime(texto)
    except (TypeError, ValueError):
        return None
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=UTC)
    segundos = (quando - now).total_seconds()
    return min(max(segundos, 0.0), RETRY_AFTER_MAX_SECONDS)
