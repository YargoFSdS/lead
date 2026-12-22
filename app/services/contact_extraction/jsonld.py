"""JSON-LD: leitura de e-mail e telefone em dados estruturados (spec 04 R21, R24, R29).

Usa `json.loads` sobre os blocos já extraídos; nunca levanta por conteúdo.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass

JSONLD_MAX_BYTES = 262_144
JSONLD_MAX_DEPTH = 20
JSONLD_MAX_BLOCKS = 20
PERSON_TYPE = "person"  # comparado em minúsculas, após o último "/", "#" ou ":"
CONTACT_KEYS = ("email", "telephone")
SCHEME_PREFIXES = ("mailto:", "tel:")
LABEL_MAX_CHARS = 80


@dataclass(frozen=True, slots=True)
class JsonLdItem:
    key: str  # "email" | "telephone"
    raw: str
    hint: str | None  # contactType do mesmo objeto, senão @type
    node_type: str | None  # @type do objeto que contém o valor
    in_person: bool  # dentro de nó Person (R24)


@dataclass(frozen=True, slots=True)
class _Pending:
    value: object
    depth: int
    in_person: bool
    hint: str | None
    node_type: str | None
    key: str | None  # None: nó a percorrer; "email"/"telephone": valor de contato


def read_jsonld(blocks: Sequence[str]) -> list[JsonLdItem]:
    items: list[JsonLdItem] = []
    for block in blocks[:JSONLD_MAX_BLOCKS]:
        items.extend(_read_block(block))
    return items


def _read_block(block: str) -> list[JsonLdItem]:
    try:
        if len(block.encode("utf-8")) > JSONLD_MAX_BYTES:
            return []
        document: object = json.loads(block)
    except (ValueError, RecursionError):
        return []
    found = _walk(document)
    return found if found is not None else []


def _walk(document: object) -> list[JsonLdItem] | None:
    """Percurso iterativo em ordem de documento. `None` se a profundidade estourar."""
    found: list[JsonLdItem] = []
    stack: list[_Pending] = [_Pending(document, 1, False, None, None, None)]
    while stack:
        pending = stack.pop()
        if pending.key is not None:
            found.extend(_contact_items(pending.key, pending))
            continue
        node = pending.value
        if isinstance(node, list):
            if pending.depth > JSONLD_MAX_DEPTH:
                return None
            children = [
                _Pending(child, pending.depth + 1, pending.in_person, None, None, None)
                for child in node
            ]
            stack.extend(reversed(children))
        elif isinstance(node, dict):
            if pending.depth > JSONLD_MAX_DEPTH:
                return None
            type_value = node.get("@type")
            in_person = pending.in_person or _is_person(_type_names(type_value))
            node_type = _label(type_value)
            hint = _label(node.get("contactType")) or node_type
            entries: list[_Pending] = []
            for key, value in node.items():
                if key in CONTACT_KEYS:
                    entries.append(_Pending(value, pending.depth, in_person, hint, node_type, key))
                else:
                    entries.append(_Pending(value, pending.depth + 1, in_person, None, None, None))
            stack.extend(reversed(entries))
    return found


def _contact_items(key: str, pending: _Pending) -> list[JsonLdItem]:
    values = pending.value if isinstance(pending.value, list) else [pending.value]
    items: list[JsonLdItem] = []
    for value in values:
        if not isinstance(value, str):
            continue
        raw = _strip_scheme(value.strip())
        if not raw:
            continue
        items.append(
            JsonLdItem(
                key=key,
                raw=raw,
                hint=pending.hint,
                node_type=pending.node_type,
                in_person=pending.in_person,
            )
        )
    return items


def _strip_scheme(text: str) -> str:
    lowered = text.lower()
    for prefix in SCHEME_PREFIXES:
        if lowered.startswith(prefix):
            return text[len(prefix) :].strip()
    return text


_SURROGATE_RE = re.compile("[\ud800-\udfff]")
_TYPE_SEPARATORS_RE = re.compile(r"[/#:]")


def _type_names(value: object) -> list[str]:
    """Textos de @type/contactType, sem surrogate solto (não codifica em UTF-8)."""
    if isinstance(value, str):
        return [_SURROGATE_RE.sub("\ufffd", value).strip()]
    if isinstance(value, list):
        return [
            _SURROGATE_RE.sub("\ufffd", item).strip() for item in value if isinstance(item, str)
        ]
    return []


def _is_person(names: list[str]) -> bool:
    """`Person`, `https://schema.org/Person` ou `schema:Person`, sem diferenciar caixa."""
    return any(_TYPE_SEPARATORS_RE.split(name)[-1].strip().lower() == PERSON_TYPE for name in names)


def _label(value: object) -> str | None:
    """Rótulo de `@type` ou `contactType`: texto, ou lista de textos unidos por ", "."""
    names = [name for name in _type_names(value) if name]
    return ", ".join(names)[:LABEL_MAX_CHARS] or None
