"""R21, R29, R33: junção dos contatos das páginas do domínio (esqueleto da T4-19; T4-38)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from app.services.contact_extraction.extractor import SiteContact


@dataclass(frozen=True, slots=True)
class Merged:
    contacts: tuple[SiteContact, ...]
    truncated: int


def merge_contacts(
    pages: Sequence[Sequence[SiteContact]],
    *,
    cap_per_type: int = 50,
) -> Merged:
    raise NotImplementedError("T4: merge_contacts")
