"""Provedor de busca Brave (spec 03, §6.9)."""

import httpx

from app.domain.models import SearchResult


def parse_brave_response(payload: object) -> list[SearchResult]:
    raise NotImplementedError("T3: parse_brave_response")


class BraveSearchProvider:
    name: str = "brave"

    def __init__(self, api_key: str, *, client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._client = client

    async def search(self, query: str, *, limit: int = 10) -> list[SearchResult]:
        raise NotImplementedError("T3: BraveSearchProvider.search")
