"""Similaridade de nome (spec 03, R16)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.services.domain_discovery.pages import PageText


@dataclass(frozen=True, slots=True)
class NameKey:
    kind: Literal["FULL", "CORE"]
    tokens: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NameMatch:
    score: float
    field: Literal["title", "site_name", "heading", "body"]
    excerpt: str  # cru, até 120 caracteres


def name_keys(trade_name: str | None, legal_name: str) -> list[NameKey]:
    raise NotImplementedError("T3: name_keys")


def name_score(keys: Sequence[NameKey], page: PageText, *, candidate_fqdn: str) -> NameMatch | None:
    raise NotImplementedError("T3: name_score")
