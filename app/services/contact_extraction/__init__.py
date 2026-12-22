"""Extração de contatos de páginas (spec 04 §5): contrato público da T4 para o handler."""

from app.services.contact_extraction.extractor import (
    ExtractionResult,
    SiteContact,
    extract_contacts,
    visible_text,
)

__all__ = ["ExtractionResult", "SiteContact", "extract_contacts", "visible_text"]
