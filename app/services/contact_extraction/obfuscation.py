"""Desofuscação local de e-mail (spec 04 R25, ADR-0005; plano, desenho interno).

Só reconstrói o que já está no HTML lido; nenhuma requisição. Telefone não é desofuscado.
"""

from __future__ import annotations

import bisect
import html as html_lib
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.core.normalize import normalize_email
from app.services.contact_extraction.emails import EMAIL_RE
from app.services.contact_extraction.text import _children, _hidden_here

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


_CF_LINK: Final = "/cdn-cgi/l/email-protection"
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
_EMAIL_CANDIDATE: Final = EMAIL_RE  # D7 procura o candidato de R22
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


class SpanIndex:
    """Intervalos disjuntos ordenados; `overlaps` em O(log n) (R29)."""

    def __init__(self) -> None:
        self._starts: list[int] = []
        self._ends: list[int] = []

    def overlaps(self, start: int, end: int) -> bool:
        i = bisect.bisect_left(self._starts, end)
        return i > 0 and self._ends[i - 1] > start

    def add(self, start: int, end: int) -> None:
        i = bisect.bisect_left(self._starts, start)
        self._starts.insert(i, start)
        self._ends.insert(i, end)


def find_obfuscated(text: str) -> list[TextMatch]:
    """D1-D4 sobre o texto como publicado; devolve o candidato reconstruído, sem filtro R22."""
    taken = SpanIndex()
    found: list[TextMatch] = []
    for code, pattern, splitter in _TEXT_PATTERNS:
        for m in pattern.finditer(text):
            start, end = m.span()
            if taken.overlaps(start, end):
                continue
            labels = splitter.split(m.group("domain")) if code != "D4" else None
            domain = ".".join(labels) if labels is not None else m.group("domain")
            candidate = f"{m.group('local')}@{domain}".lower()
            taken.add(start, end)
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


def _walk_visible(root: LexborNode | None) -> Iterator[LexborNode]:
    """Percurso iterativo em ordem de documento; pula subárvores ocultas (R26)."""
    if root is None:
        return
    stack = _children(root)[::-1]
    while stack:
        node = stack.pop()
        if _hidden_here(node):
            continue
        yield node
        stack.extend(_children(node)[::-1])


def _ancestors_of_cfemail(visible: list[LexborNode]) -> set[LexborNode]:
    """Ancestrais de algum elemento visível com data-cfemail, numa passada só (amortizada).

    A subida de cada elemento para ao encontrar um ancestral já marcado; âncoras aninhadas não
    refazem a descida da subárvore (R29).
    """
    marked: set[LexborNode] = set()
    for node in visible:
        if "data-cfemail" not in node.attributes:
            continue
        parent = node.parent
        while parent is not None and parent not in marked:
            marked.add(parent)
            parent = parent.parent
    return marked


def find_cf_markup(tree: LexborHTMLParser) -> list[MarkupHit]:
    """D5 e D6 (R25), só em elemento visível, em ordem de documento. Nunca requisita o link."""
    hits: list[MarkupHit] = []
    visible = list(_walk_visible(tree.root))
    with_cfemail_inside = _ancestors_of_cfemail(visible)
    for node in visible:
        attrs = node.attributes
        value = attrs.get("data-cfemail")
        if value is not None:
            hits.append(MarkupHit(node=node, code="D5", decoded=decode_cfemail(value)))
        href = attrs.get("href")
        if node.tag == "a" and href is not None and _CF_LINK in href:
            fragment = href.partition("#")[2]
            if fragment:
                hits.append(MarkupHit(node=node, code="D6", decoded=decode_cfemail(fragment)))
            elif node not in with_cfemail_inside:
                hits.append(MarkupHit(node=node, code="D6", decoded=None))
    return hits


def _is_n1(node: LexborNode) -> bool:
    style = node.attributes.get("style")
    if not style:
        return False
    low = style.lower()
    return "unicode-bidi" in low and "direction" in low and "rtl" in low


def _mentions_address(value: str) -> bool:
    low = value.lower()
    return "@" in low or "mailto" in low


def _is_n2(node: LexborNode) -> bool:
    attrs = node.attributes
    href = attrs.get("href")
    if (
        node.tag == "a"
        and href is not None
        and href.lstrip().lower().startswith("javascript:")
        and _mentions_address(href)
    ):
        return True
    onclick = attrs.get("onclick")
    return onclick is not None and _mentions_address(onclick)


def count_unrecoverable(tree: LexborHTMLParser) -> int:
    """N1 e N2 (R25): só detectados, 1 por ocorrência, só em elemento visível.

    N1 aninhado em N1 já contado não conta de novo; assim cada texto é lido uma vez.
    """
    count = 0
    stack: list[tuple[LexborNode, bool]] = []
    if tree.root is not None:
        stack = [(c, False) for c in _children(tree.root)[::-1]]
    while stack:
        node, inside_n1 = stack.pop()
        if _hidden_here(node):
            continue
        if not inside_n1 and _is_n1(node) and "@" in node.text(deep=True):
            count += 1
            inside_n1 = True
        if _is_n2(node):
            count += 1
        stack.extend((c, inside_n1) for c in _children(node)[::-1])
    return count
