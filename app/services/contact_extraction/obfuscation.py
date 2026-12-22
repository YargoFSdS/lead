"""Desofuscação local de e-mail (spec 04 R25, ADR-0005; plano, desenho interno).

Só reconstrói o que já está no HTML lido; nenhuma requisição. Telefone não é desofuscado.
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from typing import Final

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.core.normalize import normalize_email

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


_CF_HEX: Final = re.compile(r"[0-9A-Fa-f]{4,512}")

# Blocos de R25. Sem aninhamento ambíguo: o tempo é linear no tamanho do texto.
_L = r"[A-Za-z0-9._%+-]{1,64}"
_W = r"[A-Za-z0-9-]{1,63}"
_TLD = r"[A-Za-z]{2,24}"
_ZW = "[" + ZW_CHARS + "]"
_AT1 = r"\s*[\[\(\{]\s*(?i:at|arroba)\s*[\]\)\}]\s*"
_SEP1 = r"(?:\s*[\[\(\{]\s*(?i:dot|ponto)\s*[\]\)\}]\s*|\.)"
_AT2 = r"\s+(?:at|AT|arroba|ARROBA)\s+"
_SEP2 = r"\s+(?:dot|DOT|ponto|PONTO)\s+"
_SEP3 = r"\s*\.\s*"
_BEFORE = r"(?<![A-Za-z0-9._%+-])"
_AFTER = r"(?![A-Za-z0-9-])"


def _pattern(at: str, sep: str, dom_tail: str | None = None) -> re.Pattern[str]:
    domain = dom_tail or f"{_W}(?:{sep}{_W})*{sep}{_TLD}"
    return re.compile(f"{_BEFORE}(?P<local>{_L})(?:{at})(?P<domain>{domain}){_AFTER}")


# (código, padrão, separador para dividir os rótulos), na ordem de R25.
_TEXT_PATTERNS: Final[tuple[tuple[str, re.Pattern[str], re.Pattern[str]], ...]] = (
    ("D1", _pattern(_AT1, _SEP1), re.compile(_SEP1)),
    ("D2", _pattern(_AT2, _SEP2), re.compile(_SEP2)),
    ("D3", _pattern(r"\s+@\s+", _SEP3), re.compile(_SEP3)),
    (
        "D4",
        _pattern(
            f"(?:{_ZW}+@{_ZW}*|{_ZW}*@{_ZW}+)",
            r"\.",
            f"{_W}(?:\\.{_W})*\\.{_TLD}",
        ),
        re.compile(r"\."),
    ),
)

_ENTITY_CHUNK: Final = re.compile(
    r"(?:[A-Za-z0-9._%+@-]|&#[0-9]{2,3};|&#[xX][0-9A-Fa-f]{2};|&commat;|&period;)+"
)
_EMAIL_CANDIDATE: Final = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
    r"(?![A-Za-z0-9-])"
)
_ZW_RE: Final = re.compile(_ZW)


def decode_cfemail(hex_text: str) -> str | None:
    """Algoritmo público da proteção de e-mail da Cloudflare (R25)."""
    if len(hex_text) % 2 or _CF_HEX.fullmatch(hex_text) is None:
        return None
    data = bytes.fromhex(hex_text)
    key = data[0]
    try:
        return bytes(b ^ key for b in data[1:]).decode("utf-8")
    except UnicodeDecodeError:
        return None


def strip_invisible(text: str) -> str:
    return _ZW_RE.sub("", text)


def _overlaps(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(start < e and s < end for s, e in spans)


def find_obfuscated(text: str) -> list[TextMatch]:
    """D1-D4 sobre o texto como publicado; devolve o candidato reconstruído, sem filtro R22."""
    taken: list[tuple[int, int]] = []
    found: list[TextMatch] = []
    for code, pattern, splitter in _TEXT_PATTERNS:
        for m in pattern.finditer(text):
            start, end = m.span()
            if _overlaps(taken, start, end):
                continue
            labels = splitter.split(m.group("domain")) if code != "D4" else None
            domain = ".".join(labels) if labels is not None else m.group("domain")
            candidate = f"{m.group('local')}@{domain}".lower()
            taken.append((start, end))
            found.append(TextMatch(candidate=candidate, start=start, end=end, code=code))
    found.sort(key=lambda x: x.start)
    return found


def entity_encoded_emails(html: str) -> frozenset[str]:
    """D7: e-mails escritos com referências de caractere no HTML bruto."""
    values: set[str] = set()
    for chunk in _ENTITY_CHUNK.finditer(html):
        if "&" not in chunk.group():
            continue
        for cand in _EMAIL_CANDIDATE.finditer(html_lib.unescape(chunk.group())):
            normalized = normalize_email(cand.group())
            if normalized is not None:
                values.add(normalized)
    return frozenset(values)


def find_cf_markup(tree: LexborHTMLParser) -> list[MarkupHit]:
    raise NotImplementedError("T4: find_cf_markup")


def count_unrecoverable(tree: LexborHTMLParser) -> int:
    raise NotImplementedError("T4: count_unrecoverable")
