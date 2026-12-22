"""Evidência mínima: trecho e rótulo (spec 04 R27; plano, desenho interno)."""

from __future__ import annotations

import re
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
_CONTROL_RE: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_CF_PLACEHOLDER: Final = "[email protected]"
_ARROW: Final = " → "

Span = tuple[int, int]


def _clean(text: str) -> str:
    """Remove controles e invisíveis (ZW) e colapsa espaços."""
    return " ".join(_CONTROL_RE.sub("", strip_invisible(text)).split())


def _overlaps(a: Span, b: Span) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def _own_spans(text: str, occ: Occurrence) -> list[Span]:
    """Trechos de `text` que são o próprio valor do contato, na ordem do texto."""
    spans: list[Span] = []
    if occ.type is ContactType.EMAIL:
        spans += [(s, e) for raw, s, e in find_emails(text) if raw.lower() == occ.value]
        spans += [(m.start, m.end) for m in find_obfuscated(text) if m.candidate == occ.value]
    else:
        spans += [(s, e) for e164, _raw, s, e in find_phones(text) if e164 == occ.value]
    return sorted(spans)


def _other_spans(text: str, occ: Occurrence) -> list[Span]:
    """Tudo que a redação de R27 troca por `[…]`, antes de descontar o valor próprio."""
    spans: list[Span] = [(s, e) for _raw, s, e in find_emails(text)]
    spans += [(m.start, m.end) for m in find_obfuscated(text)]
    spans += [(s, e) for _e164, _raw, s, e in find_phones(text)]
    spans += [m.span() for m in _CPF_RE.finditer(text)]
    spans += [m.span() for m in _DIGITS_RE.finditer(text)]
    return spans


def _redact(text: str, occ: Occurrence, published: str) -> tuple[str, Span | None]:
    """Redige o texto inteiro e devolve onde ficou o valor próprio (None se ausente)."""
    own = _own_spans(text, occ)
    center: Span | None = None
    if published:
        pos = text.find(published)
        if pos >= 0:
            center = (pos, pos + len(published))
            own.append(center)
    if center is None and own:
        center = own[0]
    protected = own
    cuts = sorted(s for s in _other_spans(text, occ) if not any(_overlaps(s, p) for p in protected))
    merged: list[list[int]] = []
    for start, end in cuts:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    parts: list[str] = []
    cursor = 0
    new_center: Span | None = None
    for start, end in merged:
        if center is not None and new_center is None and center[1] <= start:
            new_center = (_len(parts) + center[0] - cursor, _len(parts) + center[1] - cursor)
        parts.append(text[cursor:start])
        parts.append(REDACTED)
        cursor = end
    if center is not None and new_center is None:
        new_center = (_len(parts) + center[0] - cursor, _len(parts) + center[1] - cursor)
    parts.append(text[cursor:])
    return "".join(parts), new_center


def _len(parts: list[str]) -> int:
    return sum(len(p) for p in parts)


def _prepare(occ: Occurrence) -> tuple[str, str, str]:
    """Texto do bloco, trecho publicado e texto da âncora, já limpos (D4, D5)."""
    block = _clean(occ.block_text)
    published = _clean(occ.published)
    anchor = _clean(occ.anchor_text)
    if occ.deobfuscated and occ.value not in block and _CF_PLACEHOLDER in block:
        block = block.replace(_CF_PLACEHOLDER, occ.value)  # D5: o que o navegador mostra
    if occ.deobfuscated and anchor == _CF_PLACEHOLDER:
        anchor = occ.value
    return block, published, anchor


def _structured(occ: Occurrence) -> str:
    head = "JSON-LD"
    if occ.structured_type:
        head += f" {_clean(occ.structured_type)}"
    if occ.structured_hint:
        head += f" ({_clean(occ.structured_hint)})"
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


def make_excerpt(occ: Occurrence) -> str:
    """1 a 160 caracteres de texto puro, com a redação de R27."""
    if occ.source is EvidenceSourceType.STRUCTURED_DATA:
        return _cap(_structured(occ))
    block, published, anchor = _prepare(occ)
    text, center = _redact(block, occ, published)
    if center is None:
        anchor_text, _ = _redact(anchor, occ, "")
        return _cap(_with_anchor(anchor_text, occ.value))
    return _cap(_window(text, center).strip() or occ.value)


def _is_value(anchor: str, occ: Occurrence, published: str) -> bool:
    if anchor.lower() in (occ.value, published.lower()):
        return True
    digits = re.sub(r"\D", "", anchor)
    return occ.type is ContactType.PHONE and len(digits) >= 8 and occ.value.endswith(digits)


def make_label(occ: Occurrence) -> str:
    """ExtractedContact.context (até 80 caracteres antes do valor); "" em STRUCTURED_DATA."""
    if occ.source is EvidenceSourceType.STRUCTURED_DATA:
        return ""
    block, published, anchor = _prepare(occ)
    text, center = _redact(block, occ, published)
    before = text[: center[0]][-LABEL_MAX_CHARS:].strip() if center is not None else ""
    extra = ""
    anchored = occ.source in (EvidenceSourceType.MAILTO, EvidenceSourceType.TEL) and anchor
    if anchored and not _is_value(anchor, occ, published):
        extra, _ = _redact(anchor, occ, "")
        extra = extra[:LABEL_MAX_CHARS]
    return " ".join(part for part in (before, extra) if part)
