"""R7-R8: leitura limitada, descompressão limitada e decode do corpo."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Final

from app.providers.http.codes import FetchCode

HTML_MIME_TYPES: Final = frozenset({"text/html", "application/xhtml+xml"})
READ_CHUNK_BYTES: Final = 65_536


def parse_mime(content_type: str | None) -> str | None:
    raise NotImplementedError("T4: parse_mime")


def decode_body(data: bytes, content_type: str | None) -> str:
    raise NotImplementedError("T4: decode_body")


async def read_limited(
    chunks: AsyncIterator[bytes],
    *,
    content_encoding: str | None,
    max_bytes: int,
    expired: Callable[[], bool],
) -> bytes | FetchCode:
    raise NotImplementedError("T4: read_limited")
