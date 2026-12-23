"""Lista de domínios que nunca são o site da empresa (spec 03, R13)."""

from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path

from app.core.normalize import registrable_domain

_DEFAULT_PATH = Path(__file__).resolve().parent / "data" / "domain_blocklist.txt"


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
        registrable = registrable_domain(fqdn)
        if registrable is None:
            return None
        return self._entries.get(registrable)


def load_blocklist(path: Path | None = None) -> Blocklist:
    source = _DEFAULT_PATH if path is None else path
    entries: dict[str, BlockCategory] = {}
    for number, raw in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2:
            raise ValueError(f"blocklist, linha {number}: esperado '<domínio> <CATEGORIA>'")
        domain, category_text = parts[0].lower(), parts[1]
        try:
            category = BlockCategory(category_text)
        except ValueError as exc:
            raise ValueError(f"blocklist, linha {number}: categoria desconhecida") from exc
        if domain in entries:
            raise ValueError(f"blocklist, linha {number}: entrada repetida")
        entries[domain] = category
    return Blocklist(entries)
