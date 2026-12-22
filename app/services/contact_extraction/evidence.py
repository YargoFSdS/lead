"""Evidência mínima: trecho e rótulo (spec 04 R27; plano, desenho interno)."""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from typing import Final

from app.domain.enums import ContactType, EvidenceSourceType
from app.services.contact_extraction.emails import find_emails
from app.services.contact_extraction.obfuscation import find_obfuscated, strip_invisible
from app.services.contact_extraction.occurrences import Occurrence
from app.services.contact_extraction.phones import find_phones

REDACTED: Final[str] = "[…]"
ELLIPSIS: Final[str] = "…"

EXCERPT_MAX_CHARS: Final[int] = 160
EXCERPT_SIDE_CHARS: Final[int] = 60
LABEL_MAX_CHARS: Final[int] = 80

_CPF_RE: Final = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}")
_DIGITS_RE: Final = re.compile(r"\d{7,}")
# Redação própria, mais larga que a extração (R22, R23): errar para o lado de esconder.
_TOKEN_RE: Final = re.compile(r"\S+")
_AT_SIGNS: Final = "@\uff20\ufe6b"  # @, ＠ (largura total) e ﹫ (pequeno)
_AT_WORDS: Final = frozenset(["at", "arroba"])
_BRACKET_AT_RE: Final = re.compile(r"\[\s*(?:@|at)\s*\]", re.IGNORECASE)
# 8 ou mais dígitos com separadores comuns de telefone/CPF/CNPJ no meio (`+351 912 345 678`).
# Separadores: hífens Unicode (\u2010-\u2015, \u2212, \uff0d) e `/ _ · * : , ;`.
_DIGIT_RUN_RE: Final = re.compile(r"\d[\d\s().+\-\u2010-\u2015\u2212\uff0d/_\u00b7*:,;]{6,}\d")
_MIN_DIGITS_REDACTED: Final = 8
_CONTROL_RE: Final = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]"
)
_CF_PLACEHOLDER: Final = "[email protected]"
_ARROW: Final = " → "

Span = tuple[int, int]


def _clean(text: str) -> str:
    """Remove controles e invisíveis (ZW) e colapsa espaços."""
    return " ".join(_CONTROL_RE.sub("", strip_invisible(text)).split())


def _overlaps(a: Span, b: Span) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _address_like_spans(text: str) -> list[Span]:
    """Trechos que parecem endereço de e-mail, sem depender da regex de extração (R27).

    Todo token sem espaço com `@`, `＠` ou `[@]`; um `@` solto ou nas pontas puxa o token vizinho
    (`x @y.z`, `x [ at ] y`). Linear: tokeniza uma vez e usa busca binária.
    """
    tokens = [m.span() for m in _TOKEN_RE.finditer(text)]
    count = len(tokens)
    marked: set[int] = set()
    for i, (start, end) in enumerate(tokens):
        token = text[start:end]
        if token.strip("()[]{}<>").lower() in _AT_WORDS:
            # `nome (arroba) dominio.tld` / `nome at dominio.tld`, sem colchete
            if 0 < i < count - 1 and "." in text[slice(*tokens[i + 1])]:
                marked.update((i - 1, i, i + 1))
            continue
        if not any(sign in token for sign in _AT_SIGNS):
            continue
        marked.add(i)
        if token[0] in _AT_SIGNS and i > 0:
            marked.add(i - 1)
        if token[-1] in _AT_SIGNS and i + 1 < count:
            marked.add(i + 1)
    starts = [start for start, _ in tokens]
    for m in _BRACKET_AT_RE.finditer(text):
        first = bisect_right(starts, m.start()) - 1
        last = bisect_right(starts, m.end() - 1) - 1
        marked.update(range(first, last + 1))
        if tokens[first][0] == m.start() and first > 0:
            marked.add(first - 1)
        if tokens[last][1] == m.end() and last + 1 < count:
            marked.add(last + 1)
    return [tokens[i] for i in sorted(marked)]


def _digit_run_spans(text: str) -> list[Span]:
    """Sequências de dígitos e separadores com 8 ou mais dígitos (telefone, CPF, CNPJ)."""
    return [
        m.span()
        for m in _DIGIT_RUN_RE.finditer(text)
        if sum(ch.isdigit() for ch in m.group()) >= _MIN_DIGITS_REDACTED
    ]


def _subtract(cut: Span, keep: list[Span], text: str) -> list[Span]:
    """`cut` sem os trechos em `keep`; sobra só o que tem letra ou dígito (pontuação não é dado)."""
    pieces = [cut]
    for k in keep:
        rest: list[Span] = []
        for a, b in pieces:
            if not _overlaps((a, b), k):
                rest.append((a, b))
                continue
            if a < k[0]:
                rest.append((a, k[0]))
            if k[1] < b:
                rest.append((k[1], b))
        pieces = rest
    return [(a, b) for a, b in pieces if any(ch.isalnum() for ch in text[a:b])]


WINDOW_MARGIN_CHARS: Final[int] = 300  # >= 80 / (3/7): a redação nunca encolhe mais que isso


class _Scan:
    """Achados de redação de um texto, calculados uma vez (sem estado global)."""

    def __init__(self, text: str) -> None:
        emails = find_emails(text)
        obfuscated = find_obfuscated(text)
        phones = find_phones(text)
        self.own: dict[tuple[ContactType, str], list[Span]] = {}
        for raw, s, e in emails:
            self.own.setdefault((ContactType.EMAIL, raw.lower()), []).append((s, e))
        for m in obfuscated:
            self.own.setdefault((ContactType.EMAIL, m.candidate), []).append((m.start, m.end))
        for e164, _raw, s, e in phones:
            self.own.setdefault((ContactType.PHONE, e164), []).append((s, e))
        spans: list[Span] = [(s, e) for _raw, s, e in emails]
        spans += [(m.start, m.end) for m in obfuscated]
        spans += [(s, e) for _e164, _raw, s, e in phones]
        spans += [m.span() for m in _CPF_RE.finditer(text)]
        spans += [m.span() for m in _DIGITS_RE.finditer(text)]
        spans += _address_like_spans(text)
        spans += _digit_run_spans(text)
        spans.sort()
        self.others = spans
        self.starts = [s for s, _ in spans]
        self.max_len = max((e - s for s, e in spans), default=0)

    def near(self, lo: int, hi: int) -> list[Span]:
        """Trechos de redação que tocam [lo, hi)."""
        i = bisect_left(self.starts, lo - self.max_len)
        out: list[Span] = []
        while i < len(self.others) and self.starts[i] < hi:
            if self.others[i][1] > lo:
                out.append(self.others[i])
            i += 1
        return out


class ScanCache:
    """Cache por chamada de extract_contacts: um texto de bloco é varrido uma única vez."""

    def __init__(self) -> None:
        self.scans: dict[str, _Scan] = {}
        self.cleaned: dict[str, str] = {}

    def scan(self, text: str) -> _Scan:
        found = self.scans.get(text)
        if found is None:
            found = self.scans[text] = _Scan(text)
        return found

    def clean(self, text: str) -> str:
        found = self.cleaned.get(text)
        if found is None:
            found = self.cleaned[text] = _clean(text)
        return found


def _redact(
    text: str,
    occ: Occurrence,
    published: str,
    cache: ScanCache | None = None,
    *,
    windowed: bool = False,
) -> tuple[str, Span | None]:
    """Redige o texto e devolve onde ficou o valor próprio (None se ausente).

    Com `windowed`, só a região de ±WINDOW_MARGIN_CHARS ao redor do valor é montada (o
    chamador só usa essa vizinhança); sem valor no texto devolve ("", None).
    """
    scan = cache.scan(text) if cache is not None else _Scan(text)
    # O valor próprio só vale onde o próprio achado delimitou: nunca por substring (R27).
    own = list(scan.own.get((occ.type, occ.value), ()))
    center: Span | None = None
    if own:
        exact = [span for span in own if published and text[span[0] : span[1]] == published]
        center = min(exact) if exact else min(own)
    lo, hi = 0, len(text)
    if windowed:
        if center is None:
            return "", None
        lo = max(0, center[0] - WINDOW_MARGIN_CHARS)
        hi = min(len(text), center[1] + WINDOW_MARGIN_CHARS)
    candidates = scan.near(lo, hi) if windowed else scan.others
    # O que toca o valor próprio perde só a parte de fora dele; o resto continua redigido.
    cuts = [piece for s in candidates for piece in _subtract(s, own, text)]
    cuts.sort()
    merged: list[list[int]] = []
    for start, end in cuts:
        start, end = max(start, lo), min(end, hi)
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    parts: list[str] = []
    done = 0  # soma dos tamanhos de `parts`
    cursor = lo
    new_center: Span | None = None
    for start, end in merged:
        if center is not None and new_center is None and center[1] <= start:
            new_center = (done + center[0] - cursor, done + center[1] - cursor)
        parts.append(text[cursor:start])
        parts.append(REDACTED)
        done += (start - cursor) + len(REDACTED)
        cursor = end
    if center is not None and new_center is None:
        new_center = (done + center[0] - cursor, done + center[1] - cursor)
    parts.append(text[cursor:hi])
    return "".join(parts), new_center


def _prepare(occ: Occurrence, cache: ScanCache | None) -> tuple[str, str, str]:
    """Texto do bloco, trecho publicado e texto da âncora, já limpos (D4, D5)."""
    block = cache.clean(occ.block_text) if cache is not None else _clean(occ.block_text)
    published = _clean(occ.published)
    anchor = _clean(occ.anchor_text)
    if occ.deobfuscated and occ.value not in block and _CF_PLACEHOLDER in block:
        block = block.replace(_CF_PLACEHOLDER, occ.value)  # D5: o que o navegador mostra
    if occ.deobfuscated and anchor == _CF_PLACEHOLDER:
        anchor = occ.value
    return block, published, anchor


def _plain(text: str) -> str:
    """Rótulo estruturado limpo e redigido (R27): nada de e-mail/telefone/CPF vizinho."""
    cleaned = _clean(text)
    scan = _Scan(cleaned)
    merged: list[list[int]] = []
    for start, end in sorted(scan.others):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    parts: list[str] = []
    cursor = 0
    for start, end in merged:
        parts += [cleaned[cursor:start], REDACTED]
        cursor = end
    parts.append(cleaned[cursor:])
    return "".join(parts)


def _structured(occ: Occurrence) -> str:
    head = "JSON-LD"
    if occ.structured_type:
        head += f" {_plain(occ.structured_type)}"
    if occ.structured_hint:
        head += f" ({_plain(occ.structured_hint)})"
    return f"{head}: {occ.value}"


def _window(text: str, center: Span) -> str:
    start, end = center
    for side in range(EXCERPT_SIDE_CHARS, -1, -1):
        left = max(0, start - side)
        right = min(len(text), end + side)
        out = text[left:right]
        if left > 0:
            out = ELLIPSIS + out
        if right < len(text):
            out += ELLIPSIS
        if len(out) <= EXCERPT_MAX_CHARS:
            return out
    return text[start:end]


def _cap(text: str) -> str:
    if len(text) <= EXCERPT_MAX_CHARS:
        return text
    return text[: EXCERPT_MAX_CHARS - 1] + ELLIPSIS


def _with_anchor(anchor: str, value: str) -> str:
    room = EXCERPT_MAX_CHARS - len(_ARROW) - len(value)
    if not anchor or room < 1:
        return value
    if len(anchor) > room:
        anchor = anchor[: room - 1] + ELLIPSIS
    return f"{anchor}{_ARROW}{value}"


def make_excerpt(occ: Occurrence, cache: ScanCache | None = None) -> str:
    """1 a 160 caracteres de texto puro, com a redação de R27."""
    if occ.source is EvidenceSourceType.STRUCTURED_DATA:
        return _cap(_structured(occ))
    block, published, anchor = _prepare(occ, cache)
    text, center = _redact(block, occ, published, cache, windowed=True)
    if center is None:
        anchor_text, _ = _redact(anchor, occ, "", cache)
        return _cap(_with_anchor(anchor_text, occ.value))
    return _cap(_window(text, center).strip() or occ.value)


def _is_value(anchor: str, occ: Occurrence, published: str) -> bool:
    if anchor.lower() in (occ.value, published.lower()):
        return True
    digits = re.sub(r"\D", "", anchor)
    return occ.type is ContactType.PHONE and len(digits) >= 8 and occ.value.endswith(digits)


def make_label(occ: Occurrence, cache: ScanCache | None = None) -> str:
    """ExtractedContact.context (até 80 caracteres antes do valor); "" em STRUCTURED_DATA."""
    if occ.source is EvidenceSourceType.STRUCTURED_DATA:
        return ""
    block, published, anchor = _prepare(occ, cache)
    text, center = _redact(block, occ, published, cache, windowed=True)
    before = text[: center[0]][-LABEL_MAX_CHARS:].strip() if center is not None else ""
    extra = ""
    anchored = occ.source in (EvidenceSourceType.MAILTO, EvidenceSourceType.TEL) and anchor
    if anchored and not _is_value(anchor, occ, published):
        extra, _ = _redact(anchor, occ, "", cache)
        extra = extra[:LABEL_MAX_CHARS]
    return " ".join(part for part in (before, extra) if part)
