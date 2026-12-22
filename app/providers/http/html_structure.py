"""Teto de estrutura do HTML, medido antes do parse (spec 04 R29).

Páginas com dezenas de milhares de tags ou aninhamento muito profundo travam o parser e os
percursos da árvore por minutos (custo quadrático). A varredura abaixo é linear, para assim que
passa de um teto e nunca levanta. Os valores são conservadores: páginas reais ficam bem abaixo.
"""

from __future__ import annotations

import re
from typing import Final

MAX_TAGS: Final = 20_000  # tags de abertura (script/style contam como uma)
MAX_DEPTH: Final = 256  # profundidade aproximada de aninhamento

_TAG_RE: Final = re.compile(r"<(!--|/?[A-Za-z][A-Za-z0-9:-]*)")
# Nunca aninham na prática ou fecham sozinhas; não contam para a profundidade.
_NO_DEPTH: Final = frozenset(
    [
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
        "p",
        "li",
        "dt",
        "dd",
        "tr",
        "td",
        "th",
        "thead",
        "tbody",
        "tfoot",
        "option",
        "optgroup",
    ]
)
_RAW_TEXT: Final = ("script", "style")


def is_oversized(html: str) -> bool:
    """Verdadeiro se o HTML passa de MAX_TAGS tags de abertura ou de MAX_DEPTH de profundidade."""
    lowered: str | None = None
    tags = depth = pos = 0
    gt_missing = False
    while True:
        m = _TAG_RE.search(html, pos)
        if m is None:
            return False
        name = m.group(1)
        pos = m.end()
        if name == "!--":
            end = html.find("-->", pos)
            if end < 0:
                return False
            pos = end + 3
            continue
        if name.startswith("/"):
            depth = max(0, depth - 1)
            continue
        tags += 1
        if tags > MAX_TAGS:
            return True
        name = name.lower()
        if name in _RAW_TEXT:
            if lowered is None:
                lowered = html.lower()
            end = lowered.find(f"</{name}", pos)
            if end < 0:
                return False
            pos = end
            continue
        if name in _NO_DEPTH:
            continue
        self_closing = False
        if not gt_missing:
            gt = html.find(">", pos)
            if gt < 0:
                gt_missing = True
            else:
                self_closing = html[gt - 1] == "/"
        if not self_closing:
            depth += 1
            if depth > MAX_DEPTH:
                return True
