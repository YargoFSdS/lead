"""Política de retentativa de busca de páginas (spec 00 §5.4.6)."""

from app.domain.enums import FetchStatus

RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({408, 425, 429, 500, 502, 503, 504})


def is_retryable(status: FetchStatus, http_status: int | None = None) -> bool:
    """Diz se a falha de busca merece nova tentativa."""
    if status in (FetchStatus.TIMEOUT, FetchStatus.NETWORK_ERROR):
        return True
    if status is FetchStatus.HTTP_ERROR:
        return http_status in RETRYABLE_HTTP_STATUSES
    return False
