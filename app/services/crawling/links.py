"""R15–R16: seleção de links relevantes (esqueleto da T4-19; implementação na T4-33)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.enums import PageKind


@dataclass(frozen=True, slots=True)
class SelectedLink:
    url: str
    kind: PageKind


def select_relevant_links(
    html: str,
    *,
    base_url: str,
    site_fqdn: str,
    kinds: Sequence[PageKind],
) -> tuple[SelectedLink, ...]:
    raise NotImplementedError("T4: select_relevant_links")
