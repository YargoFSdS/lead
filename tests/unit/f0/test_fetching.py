"""is_retryable (spec 00 §5.4.6)."""

import pytest

from app.domain.enums import FetchStatus
from app.domain.fetching import is_retryable


@pytest.mark.parametrize("status", [FetchStatus.TIMEOUT, FetchStatus.NETWORK_ERROR])
def test_transient_statuses(status: FetchStatus) -> None:
    assert is_retryable(status) is True


@pytest.mark.parametrize("code", [408, 425, 429, 500, 502, 503, 504])
def test_http_retryable(code: int) -> None:
    assert is_retryable(FetchStatus.HTTP_ERROR, code) is True


@pytest.mark.parametrize("code", [404, 403, 400, None])
def test_http_not_retryable(code: int | None) -> None:
    assert is_retryable(FetchStatus.HTTP_ERROR, code) is False


@pytest.mark.parametrize(
    "status",
    [
        FetchStatus.OK,
        FetchStatus.BLOCKED_ROBOTS,
        FetchStatus.BLOCKED_SSRF,
        FetchStatus.TOO_LARGE,
        FetchStatus.UNSUPPORTED_MIME,
        FetchStatus.TOO_MANY_REDIRECTS,
    ],
)
def test_never_retryable(status: FetchStatus) -> None:
    assert is_retryable(status, 503) is False
