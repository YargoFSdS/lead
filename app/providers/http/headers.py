"""R9-R10: cabeçalhos da requisição e Retry-After."""

from __future__ import annotations

from datetime import datetime
from typing import Final

RETRY_AFTER_MAX_SECONDS: Final = 3600.0


def validate_user_agent(user_agent: str) -> str:
    raise NotImplementedError("T4: validate_user_agent")


def request_headers(user_agent: str, host: str, *, robots: bool) -> dict[str, str]:
    raise NotImplementedError("T4: request_headers")


def parse_retry_after(value: str | None, *, now: datetime) -> float | None:
    raise NotImplementedError("T4: parse_retry_after")
