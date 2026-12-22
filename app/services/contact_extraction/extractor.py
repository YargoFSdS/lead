"""Extrator puro de contatos de uma página (spec 04 §5, R21–R29).

Não acessa rede, banco, relógio nem log com valor de contato. O HTML cru nunca sai daqui:
o resultado só leva valores normalizados, trechos curtos e rótulos (R27, R28).
"""

from __future__ import annotations

import bisect
import dataclasses
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.core.normalize import normalize_email, normalize_phone_br, registrable_domain
from app.domain.enums import ContactType, EvidenceSourceType, PageKind
from app.domain.models import ExtractedContact
from app.providers.http.html_structure import HtmlTooLarge
from app.services.contact_extraction.emails import (
    EmailVerdict,
    clean_email,
    find_emails,
    parse_mailto,
)
from app.services.contact_extraction.evidence import ScanCache, make_excerpt, make_label
from app.services.contact_extraction.jsonld import read_jsonld
from app.services.contact_extraction.obfuscation import (
    SpanIndex,
    count_unrecoverable,
    entity_encoded_emails,
    find_cf_markup,
    find_obfuscated,
)
from app.services.contact_extraction.occurrences import Occurrence
from app.services.contact_extraction.personal import looks_personal
from app.services.contact_extraction.phones import find_phones, parse_tel
from app.services.contact_extraction.text import (
    BLOCK_TAGS,
    TextIndex,
    _children,
    collapse,
    parse,
    prune_hidden,
)
from app.services.contact_extraction.text import visible_text as visible_text

MAX_CONTACTS_PER_TYPE = 50
PAGE_URL_MAX_CHARS = 300
_ORDER_STEP = 1_000_000  # posição do nó * passo + deslocamento no texto

_COUNTER_KEYS = (
    "personal_emails_marked",
    "personal_phones_marked",
    "deobfuscated",
    "obfuscated_skipped",
    "technical_emails_skipped",
    "junk_skipped",
    "contacts_truncated",
    "extract_errors",
    "skipped_oversized",
)

_STRENGTH = {
    EvidenceSourceType.MAILTO: 0,
    EvidenceSourceType.TEL: 0,
    EvidenceSourceType.STRUCTURED_DATA: 1,
    EvidenceSourceType.PAGE_TEXT: 2,
}


@dataclass(frozen=True, slots=True)
class SiteContact:
    contact: ExtractedContact  # tipo da spec 00; a T4 preenche page_kind sempre
    captured_at: datetime
    excerpt: str  # 1 a 160 caracteres (R27)


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    contacts: tuple[SiteContact, ...]
    # personal_emails_marked, personal_phones_marked, deobfuscated, obfuscated_skipped,
    # technical_emails_skipped, junk_skipped, contacts_truncated, extract_errors (exceção engolida),
    # skipped_oversized (página acima do teto de estrutura, R29)
    counters: Mapping[str, int]


def _empty(**counted: int) -> ExtractionResult:
    counters = dict.fromkeys(_COUNTER_KEYS, 0)
    counters.update(counted)
    return ExtractionResult(contacts=(), counters=counters)


class _Skips:
    """Contadores de descarte. Lixo e técnico contam por candidato distinto na página."""

    def __init__(self) -> None:
        self.rejected: set[tuple[EmailVerdict, str]] = set()
        self.obfuscated = 0
        self._verdicts: dict[str, str | None] = {}

    def email(self, candidate: str) -> str | None:
        """Valor aceito (R22) ou None, já registrando o descarte (memoizado por candidato, R29)."""
        if candidate in self._verdicts:
            return self._verdicts[candidate]
        value, verdict = clean_email(candidate)
        if value is None:
            self.rejected.add((verdict, candidate.strip().lower()))
        self._verdicts[candidate] = value
        return value

    def count(self, verdict: EmailVerdict) -> int:
        return sum(1 for v, _ in self.rejected if v is verdict)


def _page_url(url: str) -> str:
    parts = urlsplit(url)
    clean = f"{parts.scheme}://{parts.netloc}{parts.path}" if parts.netloc else parts.path
    return clean[:PAGE_URL_MAX_CHARS]


def _walk(root: LexborNode) -> Iterator[tuple[int, LexborNode, LexborNode]]:
    """Percurso iterativo em ordem de documento: posição, nó e bloco mais próximo (R27).

    O bloco desce junto com o percurso (sem subir ancestrais por nó): é o pai, se ele está em
    BLOCK_TAGS, senão o bloco do pai.
    """
    above = _nearest_block(root)
    stack = [(child, root if root.tag in BLOCK_TAGS else above) for child in _children(root)[::-1]]
    index = 0
    while stack:
        node, block = stack.pop()
        yield index, node, block
        index += 1
        inner = node if node.tag in BLOCK_TAGS else block
        stack.extend((child, inner) for child in _children(node)[::-1])


def _nearest_block(node: LexborNode) -> LexborNode:
    current: LexborNode | None = node.parent
    top = node
    while current is not None:
        if current.tag in BLOCK_TAGS:
            return current
        top = current
        current = current.parent
    return top


def _jsonld_blocks(tree: LexborHTMLParser) -> list[str]:
    blocks: list[str] = []
    for node in tree.css("script"):
        kind = node.attributes.get("type")
        if kind is not None and kind.strip().lower() == "application/ld+json":
            blocks.append(node.text(deep=True, strip=False))
    return blocks


def _phone(raw: str) -> str | None:
    e164 = normalize_phone_br(raw)
    if e164 is None or not e164.startswith("+55"):
        return None
    return e164


def _structured(tree: LexborHTMLParser, skips: _Skips, out: list[Occurrence]) -> None:
    for position, item in enumerate(read_jsonld(_jsonld_blocks(tree))):
        if item.key == "email":
            kind = ContactType.EMAIL
            value = skips.email(item.raw)
        else:
            kind = ContactType.PHONE
            value = _phone(item.raw)
        if value is None:
            continue
        out.append(
            Occurrence(
                type=kind,
                value=value,
                source=EvidenceSourceType.STRUCTURED_DATA,
                order=position,
                person_node=item.in_person,
                structured_hint=item.hint,
                structured_type=item.node_type,
            )
        )


def _anchors(
    index: int,
    node: LexborNode,
    block: Callable[[], str],
    skips: _Skips,
    out: list[Occurrence],
) -> None:
    href = node.attributes.get("href")
    if node.tag != "a" or href is None:
        return
    anchor = collapse(node.text(deep=True))
    base = index * _ORDER_STEP
    for part in parse_mailto(href):
        value = skips.email(part.strip())
        if value is not None:
            out.append(
                Occurrence(
                    type=ContactType.EMAIL,
                    value=value,
                    source=EvidenceSourceType.MAILTO,
                    order=base,
                    block_text=block(),
                    anchor_text=anchor,
                )
            )
    phone = parse_tel(href)
    if phone is not None:
        out.append(
            Occurrence(
                type=ContactType.PHONE,
                value=phone,
                source=EvidenceSourceType.TEL,
                order=base,
                block_text=block(),
                anchor_text=anchor,
            )
        )


def _page_text(
    pieces: list[tuple[int, str]],
    block: Callable[[], str],
    skips: _Skips,
    out: list[Occurrence],
) -> None:
    """Procura e-mail e telefone no texto próprio do bloco (R21 PAGE_TEXT)."""
    starts: list[int] = []
    length = 0
    for _position, piece in pieces:
        starts.append(length)
        length += len(piece) + 1
    text = " ".join(piece for _position, piece in pieces) + " "

    def order_of(offset: int) -> int:
        slot = bisect.bisect_right(starts, offset) - 1
        return pieces[slot][0] * _ORDER_STEP + min(offset - starts[slot], _ORDER_STEP - 1)

    obfuscated = find_obfuscated(text)
    for match in obfuscated:
        value = skips.email(match.candidate)
        if value is not None:
            out.append(
                Occurrence(
                    type=ContactType.EMAIL,
                    value=value,
                    source=EvidenceSourceType.PAGE_TEXT,
                    order=order_of(match.start),
                    deobfuscated=True,
                    block_text=block(),
                    published=text[match.start : match.end],
                )
            )
    taken = SpanIndex()
    for m in obfuscated:
        taken.add(m.start, m.end)
    for raw, start, end in find_emails(text):
        if taken.overlaps(start, end):
            continue
        value = skips.email(raw)
        if value is not None:
            out.append(
                Occurrence(
                    type=ContactType.EMAIL,
                    value=value,
                    source=EvidenceSourceType.PAGE_TEXT,
                    order=order_of(start),
                    block_text=block(),
                    published=raw,
                )
            )
    for e164, raw, start, _end in find_phones(text):
        out.append(
            Occurrence(
                type=ContactType.PHONE,
                value=e164,
                source=EvidenceSourceType.PAGE_TEXT,
                order=order_of(start),
                block_text=block(),
                published=raw,
            )
        )


def _mark_entity(occ: Occurrence, entities: frozenset[str]) -> Occurrence:
    """D7: o valor foi escrito com referência de caractere em algum ponto da página."""
    marked = (
        occ.type is ContactType.EMAIL
        and occ.source in (EvidenceSourceType.MAILTO, EvidenceSourceType.PAGE_TEXT)
        and occ.value in entities
    )
    return dataclasses.replace(occ, deobfuscated=True) if marked else occ


def _cloudflare(
    tree: LexborHTMLParser,
    positions: dict[LexborNode, int],
    blocks_of: dict[LexborNode, LexborNode],
    text_of: Callable[[LexborNode], str],
    skips: _Skips,
    out: list[Occurrence],
) -> None:
    """D5 e D6 (R25): decodificação local; o link nunca é requisitado."""
    for hit in find_cf_markup(tree):
        if hit.decoded is None or normalize_email(hit.decoded) is None:
            skips.obfuscated += 1
            continue
        value = skips.email(hit.decoded)
        if value is None:
            continue
        is_link = hit.code == "D6"
        out.append(
            Occurrence(
                type=ContactType.EMAIL,
                value=value,
                source=EvidenceSourceType.MAILTO if is_link else EvidenceSourceType.PAGE_TEXT,
                order=positions.get(hit.node, 0) * _ORDER_STEP,
                deobfuscated=True,
                block_text=text_of(blocks_of.get(hit.node) or _nearest_block(hit.node)),
                anchor_text=collapse(hit.node.text(deep=True)) if is_link else "",
            )
        )


def _occurrences(tree: LexborHTMLParser, html: str, skips: _Skips) -> list[Occurrence]:
    out: list[Occurrence] = []
    _structured(tree, skips, out)
    root = tree.root
    if root is None:
        return out
    prune_hidden(tree)
    blocks: dict[LexborNode, list[tuple[int, str]]] = {}
    block_texts: dict[LexborNode, str] = {}
    pending_anchors: list[tuple[int, LexborNode, LexborNode]] = []
    positions: dict[LexborNode, int] = {}
    blocks_of: dict[LexborNode, LexborNode] = {}
    for index, node, block in _walk(root):
        positions[node] = index
        blocks_of[node] = block
        if node.tag == "-text":
            piece = collapse(node.text(deep=False))
            if piece:
                blocks.setdefault(block, []).append((index, piece))
        elif node.tag == "a":
            pending_anchors.append((index, node, block))

    texts = TextIndex(root)

    def text_of(block: LexborNode) -> str:
        if block not in block_texts:
            block_texts[block] = texts.text(block)
        return block_texts[block]

    def lazy(block: LexborNode) -> Callable[[], str]:
        return lambda: text_of(block)

    for index, node, block in pending_anchors:
        _anchors(index, node, lazy(block), skips, out)
    for block, pieces in blocks.items():
        _page_text(pieces, lazy(block), skips, out)
    _cloudflare(tree, positions, blocks_of, text_of, skips, out)
    skips.obfuscated += count_unrecoverable(tree)
    entities = entity_encoded_emails(html)
    return [_mark_entity(occ, entities) for occ in out]


@dataclass(slots=True)
class _Merged:
    winner: Occurrence
    personal: bool
    all_deobfuscated: bool


def _merge(occurrences: list[Occurrence], site_fqdn: str) -> list[_Merged]:
    merged: dict[tuple[ContactType, str], _Merged] = {}
    for occ in occurrences:
        key = (occ.type, occ.value)
        current = merged.get(key)
        if current is not None:
            # O valor é o mesmo: `looks_personal` já foi avaliado na primeira ocorrência (R29).
            current.personal = current.personal or occ.person_node
            current.all_deobfuscated = current.all_deobfuscated and occ.deobfuscated
            if _rank(occ) < _rank(current.winner):
                current.winner = occ
            continue
        personal = occ.person_node
        if occ.type is ContactType.EMAIL and not personal:
            personal = looks_personal(occ.value.rpartition("@")[0], site_fqdn=site_fqdn)
        merged[key] = _Merged(occ, personal, occ.deobfuscated)
    return list(merged.values())


def _rank(occ: Occurrence) -> tuple[int, bool, int]:
    return (_STRENGTH[occ.source], occ.deobfuscated, occ.order)


def _build(
    merged: _Merged,
    *,
    page_url: str,
    page_kind: PageKind,
    domain: str | None,
    captured_at: datetime,
    cache: ScanCache,
) -> SiteContact:
    occ = merged.winner
    contact = ExtractedContact(
        type=occ.type,
        normalized_value=occ.value,
        page_url=page_url,
        page_kind=page_kind,
        source_type=occ.source,
        context=make_label(occ, cache),
        structured_hint=occ.structured_hint,
        site_registrable_domain=domain,
        looks_personal=merged.personal,
        deobfuscated=merged.all_deobfuscated,
    )
    return SiteContact(contact=contact, captured_at=captured_at, excerpt=make_excerpt(occ, cache))


def _extract(
    html: str, page_url: str, page_kind: PageKind, site_fqdn: str, captured_at: datetime
) -> ExtractionResult:
    tree = parse(html)
    skips = _Skips()
    occurrences = _occurrences(tree, html, skips)
    merged = _merge(occurrences, site_fqdn)
    merged.sort(key=lambda m: (m.winner.type is ContactType.PHONE, *_rank_order(m.winner)))
    kept: list[_Merged] = []
    truncated = 0
    per_type: dict[ContactType, int] = {}
    for item in merged:
        count = per_type.get(item.winner.type, 0)
        if count >= MAX_CONTACTS_PER_TYPE:
            truncated += 1
            continue
        per_type[item.winner.type] = count + 1
        kept.append(item)
    url = _page_url(page_url)
    domain = registrable_domain(site_fqdn)
    cache = ScanCache()
    contacts = tuple(
        _build(
            m,
            page_url=url,
            page_kind=page_kind,
            domain=domain,
            captured_at=captured_at,
            cache=cache,
        )
        for m in kept
    )
    counters = dict.fromkeys(_COUNTER_KEYS, 0)
    counters["personal_emails_marked"] = sum(
        1 for m in kept if m.personal and m.winner.type is ContactType.EMAIL
    )
    counters["personal_phones_marked"] = sum(
        1 for m in kept if m.personal and m.winner.type is ContactType.PHONE
    )
    counters["deobfuscated"] = sum(1 for m in kept if m.all_deobfuscated)
    counters["obfuscated_skipped"] = skips.obfuscated
    counters["technical_emails_skipped"] = skips.count(EmailVerdict.TECHNICAL)
    counters["junk_skipped"] = skips.count(EmailVerdict.JUNK)
    counters["contacts_truncated"] = truncated
    return ExtractionResult(contacts=contacts, counters=counters)


def skipped_result() -> ExtractionResult:
    """Resultado de uma página que não pôde ser processada (R29): vazio, contado como oversized."""
    return _empty(skipped_oversized=1)


def _rank_order(occ: Occurrence) -> tuple[int, int]:
    return (_STRENGTH[occ.source], occ.order)


def extract_contacts(
    html: str,
    *,
    page_url: str,
    page_kind: PageKind,
    site_fqdn: str,
    captured_at: datetime,
) -> ExtractionResult:
    try:
        return _extract(html, page_url, page_kind, site_fqdn, captured_at)
    except HtmlTooLarge:
        return _empty(skipped_oversized=1)  # R29: estrutura acima do teto
    except Exception:
        # R29: conteúdo hostil nunca levanta; o erro não é logado (poderia carregar dado da página),
        # mas fica contado.
        return _empty(extract_errors=1)
