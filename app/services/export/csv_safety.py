"""Neutralização de fórmula em células de CSV (R18, R20)."""

from __future__ import annotations

import re
from collections.abc import Sequence

_DANGEROUS = frozenset("=+-@\t\r＝＋－＠")
_LEADING = " \t\r\n"
_E164 = re.compile(r"\+[1-9][0-9]{7,14}")
_KEEP = frozenset("\t\r\n")


def _is_control(char: str) -> bool:
    code = ord(char)
    return (code < 0x20 or 0x80 <= code <= 0x9F) and char not in _KEEP


def sanitize_cell(value: str | None, *, e164_phone: bool = False) -> str:
    """Neutraliza fórmula (R18): remove controles, troca quebras por espaço, prefixa `'`."""
    if value is None:
        return ""
    text = "".join(c for c in value if not _is_control(c))
    marked = text[:1] in _DANGEROUS or text.lstrip(_LEADING)[:1] in _DANGEROUS
    if marked and e164_phone and _E164.fullmatch(text):
        marked = False
    text = re.sub(r"[\t\r\n]+", " ", text)
    return f"'{text}" if marked else text


def join_sanitized(items: Sequence[str], sep: str = "; ") -> str:
    """Sanitiza cada item, une com `sep` e sanitiza a célula inteira (ADR-0007)."""
    return sanitize_cell(sep.join(sanitize_cell(item) for item in items))
