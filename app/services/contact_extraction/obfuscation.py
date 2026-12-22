"""Desofuscação local de e-mail (spec 04 R25, ADR-0005; plano, desenho interno).

Só reconstrói o que já está no HTML lido; nenhuma requisição. Telefone não é desofuscado.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from selectolax.lexbor import LexborHTMLParser, LexborNode

# R25: ZW = [\u200B\u200C\u200D\u2060\uFEFF\u00AD]
ZW_CHARS: Final[str] = "\u200b\u200c\u200d\u2060\ufeff\u00ad"


@dataclass(frozen=True, slots=True)
class TextMatch:
    candidate: str
    start: int
    end: int
    code: str  # "D1" .. "D4"


@dataclass(frozen=True, slots=True)
class MarkupHit:
    node: LexborNode
    code: str  # "D5" | "D6"
    decoded: str | None  # None = não decodificou


def decode_cfemail(hex_text: str) -> str | None:
    raise NotImplementedError("T4: decode_cfemail")


def strip_invisible(text: str) -> str:
    raise NotImplementedError("T4: strip_invisible")


def find_obfuscated(text: str) -> list[TextMatch]:
    raise NotImplementedError("T4: find_obfuscated")


def entity_encoded_emails(html: str) -> frozenset[str]:
    raise NotImplementedError("T4: entity_encoded_emails")


def find_cf_markup(tree: LexborHTMLParser) -> list[MarkupHit]:
    raise NotImplementedError("T4: find_cf_markup")


def count_unrecoverable(tree: LexborHTMLParser) -> int:
    raise NotImplementedError("T4: count_unrecoverable")
