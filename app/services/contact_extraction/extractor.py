"""Extrator puro de contatos de uma página (spec 04 §5, R21–R29).

Não acessa rede, banco, relógio nem log com valor de contato.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from app.domain.enums import PageKind
from app.domain.models import ExtractedContact
from app.services.contact_extraction.text import visible_text as visible_text


@dataclass(frozen=True, slots=True)
class SiteContact:
    contact: ExtractedContact  # tipo da spec 00; a T4 preenche page_kind sempre
    captured_at: datetime
    excerpt: str  # 1 a 160 caracteres (R27)


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    contacts: tuple[SiteContact, ...]
    # personal_emails_marked, personal_phones_marked, deobfuscated, obfuscated_skipped,
    # technical_emails_skipped, junk_skipped, contacts_truncated
    counters: Mapping[str, int]


def extract_contacts(
    html: str,
    *,
    page_url: str,
    page_kind: PageKind,
    site_fqdn: str,
    captured_at: datetime,
) -> ExtractionResult:
    raise NotImplementedError("T4: extract_contacts")
