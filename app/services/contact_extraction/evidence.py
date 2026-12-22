"""Evidência mínima: trecho e rótulo (spec 04 R27; plano, desenho interno)."""

from __future__ import annotations

from typing import Final

from app.services.contact_extraction.occurrences import Occurrence

REDACTED: Final[str] = "[…]"


def make_excerpt(occ: Occurrence) -> str:
    """1 a 160 caracteres de texto puro, com a redação de R27."""
    raise NotImplementedError("T4: make_excerpt")


def make_label(occ: Occurrence) -> str:
    """ExtractedContact.context (até 80 caracteres antes do valor); "" em STRUCTURED_DATA."""
    raise NotImplementedError("T4: make_label")
