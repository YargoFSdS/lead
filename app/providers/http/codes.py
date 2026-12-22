"""Códigos de falha do fetcher e mapeamento para FetchStatus (R10)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.domain.enums import FetchStatus
from app.domain.models import FetchedPage


class FetchCode(StrEnum):
    INVALID_URL = "INVALID_URL"
    SCHEME_NOT_ALLOWED = "SCHEME_NOT_ALLOWED"
    CREDENTIALS_IN_URL = "CREDENTIALS_IN_URL"
    HOST_NOT_ALLOWED = "HOST_NOT_ALLOWED"
    PORT_NOT_ALLOWED = "PORT_NOT_ALLOWED"
    ADDRESS_BLOCKED = "ADDRESS_BLOCKED"
    ADDRESS_MISMATCH = "ADDRESS_MISMATCH"
    DNS_NOT_FOUND = "DNS_NOT_FOUND"
    DNS_ERROR = "DNS_ERROR"
    CONNECT_ERROR = "CONNECT_ERROR"
    TLS_ERROR = "TLS_ERROR"
    TIMEOUT = "TIMEOUT"
    TOO_MANY_REDIRECTS = "TOO_MANY_REDIRECTS"
    RESPONSE_TOO_LARGE = "RESPONSE_TOO_LARGE"
    MIME_NOT_ALLOWED = "MIME_NOT_ALLOWED"
    ENCODING_NOT_ALLOWED = "ENCODING_NOT_ALLOWED"
    HTTP_STATUS = "HTTP_STATUS"
    PROTOCOL_ERROR = "PROTOCOL_ERROR"
    ROBOTS_DISALLOWED = "ROBOTS_DISALLOWED"
    ROBOTS_UNAVAILABLE = "ROBOTS_UNAVAILABLE"
    ROBOTS_DELAY_EXCEEDED = "ROBOTS_DELAY_EXCEEDED"


FETCH_STATUS_BY_CODE: Final[Mapping[FetchCode, FetchStatus]] = {}  # T4-04


def code_is_retryable(code: FetchCode, http_status: int | None) -> bool:
    raise NotImplementedError("T4: code_is_retryable")


@dataclass(frozen=True, slots=True)
class FetchOutcome:
    page: FetchedPage
    code: FetchCode | None
    hop: int = 0
