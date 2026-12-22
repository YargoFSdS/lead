"""Limites de upload e nome de arquivo (spec 08, §6 R4 itens 1 a 3; D8-5)."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Final

from app.api.errors import api_error
from app.core.logging import mask_text

UPLOAD_CHUNK_BYTES: Final = 65_536
MAX_FILENAME_CHARS: Final = 100
DEFAULT_FILENAME: Final = "upload.csv"
_FORBIDDEN_CHARS: Final = re.compile(r"[^A-Za-z0-9._-]")


def safe_upload_filename(raw: str | None) -> str:
    """Nome-base, mascarado, só `[A-Za-z0-9._-]`, até 100 caracteres (R4 item 3)."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = mask_text(name)
    name = _FORBIDDEN_CHARS.sub("_", name)
    name = name[:MAX_FILENAME_CHARS]
    return name or DEFAULT_FILENAME


def check_declared_length(content_length: str | None, limit: int) -> None:
    """413 se `Content-Length` declarado passa do limite; ausente ou inválido não decide."""
    if content_length is None:
        return
    try:
        declared = int(content_length)
    except ValueError:
        return
    if declared > limit:
        raise api_error("API_PAYLOAD_TOO_LARGE")


async def count_limited(read: Callable[[int], Awaitable[bytes]], limit: int) -> int:
    """Lê em blocos de 64 KiB e para no primeiro bloco que passa de `limit` (413)."""
    total = 0
    while True:
        chunk = await read(UPLOAD_CHUNK_BYTES)
        if not chunk:
            return total
        total += len(chunk)
        if total > limit:
            raise api_error("API_PAYLOAD_TOO_LARGE")
