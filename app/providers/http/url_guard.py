"""R1-R3: validação sintática da URL (pura)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from app.providers.http.codes import FetchCode

MAX_REDIRECTS: Final = 3
ALLOWED_PORTS: Final = frozenset({80, 443})


@dataclass(frozen=True, slots=True)
class GuardedUrl:
    scheme: Literal["http", "https"]
    host: str
    port: Literal[80, 443]
    path_and_query: str


def guard_url(url: str) -> GuardedUrl | FetchCode:
    raise NotImplementedError("T4: guard_url")
