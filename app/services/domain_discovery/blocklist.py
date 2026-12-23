"""Lista de domínios que nunca são o site da empresa (spec 03, R13)."""

from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path


class BlockCategory(StrEnum):
    AGGREGATOR = "AGGREGATOR"
    SOCIAL = "SOCIAL"
    MARKETPLACE = "MARKETPLACE"
    DIRECTORY = "DIRECTORY"
    HOSTING = "HOSTING"
    OTHER = "OTHER"


class Blocklist:
    def __init__(self, entries: Mapping[str, BlockCategory]) -> None:
        self._entries = dict(entries)

    def category_of(self, fqdn: str) -> BlockCategory | None:
        raise NotImplementedError("T3: Blocklist.category_of")


def load_blocklist(path: Path | None = None) -> Blocklist:
    raise NotImplementedError("T3: load_blocklist")
