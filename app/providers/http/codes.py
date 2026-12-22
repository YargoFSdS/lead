"""Códigos de falha do fetcher e mapeamento para FetchStatus (R10)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final
from urllib.parse import urlsplit

from app.domain.enums import FetchStatus
from app.domain.fetching import RETRYABLE_HTTP_STATUSES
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


FETCH_STATUS_BY_CODE: Final[Mapping[FetchCode, FetchStatus]] = {
    FetchCode.INVALID_URL: FetchStatus.BLOCKED_SSRF,
    FetchCode.SCHEME_NOT_ALLOWED: FetchStatus.BLOCKED_SSRF,
    FetchCode.CREDENTIALS_IN_URL: FetchStatus.BLOCKED_SSRF,
    FetchCode.HOST_NOT_ALLOWED: FetchStatus.BLOCKED_SSRF,
    FetchCode.PORT_NOT_ALLOWED: FetchStatus.BLOCKED_SSRF,
    FetchCode.ADDRESS_BLOCKED: FetchStatus.BLOCKED_SSRF,
    FetchCode.ADDRESS_MISMATCH: FetchStatus.BLOCKED_SSRF,
    FetchCode.ROBOTS_DISALLOWED: FetchStatus.BLOCKED_ROBOTS,
    FetchCode.ROBOTS_DELAY_EXCEEDED: FetchStatus.BLOCKED_ROBOTS,
    FetchCode.DNS_ERROR: FetchStatus.NETWORK_ERROR,
    FetchCode.CONNECT_ERROR: FetchStatus.NETWORK_ERROR,
    FetchCode.PROTOCOL_ERROR: FetchStatus.NETWORK_ERROR,
    FetchCode.DNS_NOT_FOUND: FetchStatus.NETWORK_ERROR,
    FetchCode.TLS_ERROR: FetchStatus.NETWORK_ERROR,
    FetchCode.TIMEOUT: FetchStatus.TIMEOUT,
    FetchCode.ROBOTS_UNAVAILABLE: FetchStatus.TIMEOUT,
    FetchCode.TOO_MANY_REDIRECTS: FetchStatus.TOO_MANY_REDIRECTS,
    FetchCode.RESPONSE_TOO_LARGE: FetchStatus.TOO_LARGE,
    FetchCode.MIME_NOT_ALLOWED: FetchStatus.UNSUPPORTED_MIME,
    FetchCode.ENCODING_NOT_ALLOWED: FetchStatus.UNSUPPORTED_MIME,
    FetchCode.HTTP_STATUS: FetchStatus.HTTP_ERROR,
}

# Retentáveis sem depender do status HTTP (R10). HTTP_STATUS é decidido por RETRYABLE_HTTP_STATUSES.
_RETRYABLE_CODES: Final[frozenset[FetchCode]] = frozenset(
    {
        FetchCode.DNS_ERROR,
        FetchCode.CONNECT_ERROR,
        FetchCode.PROTOCOL_ERROR,
        FetchCode.TIMEOUT,
        FetchCode.ROBOTS_UNAVAILABLE,
    }
)


def code_is_retryable(code: FetchCode, http_status: int | None) -> bool:
    if code is FetchCode.HTTP_STATUS:
        return http_status is not None and http_status in RETRYABLE_HTTP_STATUSES
    return code in _RETRYABLE_CODES


@dataclass(frozen=True, slots=True, repr=False)
class FetchOutcome:
    page: FetchedPage = field(repr=False)
    code: FetchCode | None
    hop: int = 0

    def __repr__(self) -> str:
        """R12: só código, salto, status e host; nunca caminho, query nem corpo."""
        try:
            host = urlsplit(self.page.final_url).hostname
        except ValueError:
            host = None
        return (
            f"FetchOutcome(code={self.code}, hop={self.hop}, status={self.page.status.value}, "
            f"http_status={self.page.http_status}, host={host})"
        )
