"""Provedor de busca Brave (spec 03, §6.9, R38 e R39)."""

import contextlib
import math
from collections.abc import Mapping
from urllib.parse import urlsplit

import httpx

from app.core.errors import (
    AppError,
    ProviderAuthError,
    ProviderPermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
)
from app.core.usage import report_usage
from app.domain.models import SearchResult
from app.services.domain_discovery.constants import (
    BRAVE_TIMEOUT_SECONDS,
    RETRY_AFTER_MAX_SECONDS,
)

_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
_MAX_QUERY_CHARS = 600
_MAX_QUERY_WORDS = 75
_MIN_COUNT = 1
_MAX_COUNT = 20

_QUOTA_CODES = frozenset({"QUOTA_LIMITED", "USAGE_LIMIT_EXCEEDED", "CREDIT_EXHAUSTED"})
_AUTH_CODES = frozenset(
    {
        "SUBSCRIPTION_TOKEN_INVALID",
        "SUBSCRIPTION_NOT_FOUND",
        "RESOURCE_NOT_ALLOWED",
        "OPTION_NOT_IN_PLAN",
    }
)


def _bad_response() -> ProviderPermanentError:
    return ProviderPermanentError("", error_code="SEARCH_BAD_RESPONSE")


def parse_brave_response(payload: object) -> list[SearchResult]:
    """Função pura: lê só `web.results[].url/title/description` (spec 03, §6.9)."""
    if not isinstance(payload, dict):
        raise _bad_response()
    web = payload.get("web")
    if web is None:
        return []
    if not isinstance(web, dict):
        raise _bad_response()
    raw_results = web.get("results", [])
    if not isinstance(raw_results, list):
        raise _bad_response()
    results: list[SearchResult] = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not isinstance(url, str) or not _is_http_url(url):
            continue
        title = item.get("title")
        description = item.get("description")
        results.append(
            SearchResult(
                position=len(results) + 1,
                url=url,
                title=title if isinstance(title, str) else "",
                snippet=description if isinstance(description, str) else "",
            )
        )
    return results


def _is_http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def _prepare_query(query: str) -> str:
    words = query.split()
    if not words:
        raise ValueError("consulta vazia")
    kept: list[str] = []
    length = 0
    for word in words[:_MAX_QUERY_WORDS]:
        extra = len(word) + (1 if kept else 0)
        if length + extra > _MAX_QUERY_CHARS:
            break
        kept.append(word)
        length += extra
    if not kept:  # uma única palavra maior que o limite: não há onde cortar
        return words[0][:_MAX_QUERY_CHARS]
    return " ".join(kept)


def _error_code(response: httpx.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    if not isinstance(body, dict):
        return None
    error = body.get("error")
    if not isinstance(error, dict):
        return None
    code = error.get("code")
    return code if isinstance(code, str) else None


def _retry_after(headers: Mapping[str, str]) -> float | None:
    raw = headers.get("retry-after")
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0:
        return float(RETRY_AFTER_MAX_SECONDS)
    return min(value, float(RETRY_AFTER_MAX_SECONDS))


def _map_error(response: httpx.Response) -> AppError:
    code = _error_code(response)
    status = response.status_code
    if code in _QUOTA_CODES:
        return ProviderPermanentError("", error_code="SEARCH_QUOTA_EXHAUSTED")
    if code in _AUTH_CODES:
        return ProviderAuthError("", error_code="SEARCH_AUTH")
    if code == "INTERNAL":
        return ProviderTemporaryError("", error_code="SEARCH_UNAVAILABLE")
    if code == "RATE_LIMITED" or status == 429:
        return ProviderRateLimitedError(
            "",
            error_code="SEARCH_RATE_LIMITED",
            retry_after_seconds=_retry_after(response.headers),
        )
    if status >= 500:
        return ProviderTemporaryError("", error_code="SEARCH_UNAVAILABLE")
    return ProviderPermanentError("", error_code="SEARCH_BAD_REQUEST")


class BraveSearchProvider:
    name: str = "brave"

    def __init__(self, api_key: str, *, client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._client = client

    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        q = _prepare_query(query)
        count = max(_MIN_COUNT, min(_MAX_COUNT, limit))
        if self._client is not None:
            results = await self._request(self._client, q, count)
        else:
            async with httpx.AsyncClient(
                trust_env=False, timeout=float(BRAVE_TIMEOUT_SECONDS)
            ) as client:
                results = await self._request(client, q, count)
        return results[:count]

    async def _request(self, client: httpx.AsyncClient, q: str, count: int) -> list[SearchResult]:
        params = {
            "q": q,
            "count": str(count),
            "country": "BR",
            "search_lang": "pt-br",
            "ui_lang": "pt-BR",
            "spellcheck": "false",
            "text_decorations": "false",
            "result_filter": "web",
            "extra_snippets": "false",
        }
        headers = {"X-Subscription-Token": self._api_key, "Accept": "application/json"}
        try:
            response = await client.get(_ENDPOINT, params=params, headers=headers)
        except httpx.TimeoutException:
            report_usage(units=0)
            raise ProviderTimeoutError("", error_code="SEARCH_UNAVAILABLE") from None
        except httpx.HTTPError:
            report_usage(units=0)
            raise ProviderTemporaryError("", error_code="SEARCH_UNAVAILABLE") from None
        status = response.status_code
        if status != 200:
            report_usage(units=0, metadata={"http_status": status})
            raise _map_error(response)
        report_usage(units=1, metadata={"http_status": 200})
        payload: object = None
        with contextlib.suppress(ValueError, RecursionError):
            payload = response.json()
        return parse_brave_response(payload)
