"""Texto visível e blocos de texto (spec 04 R26, R27; plano, desenho interno).

Usa o parser lexbor (`selectolax.lexbor`); o módulo `selectolax.parser` da versão instalada
levanta ImportError de propósito.
"""

from __future__ import annotations

import bisect
import re

from selectolax.lexbor import LexborHTMLParser, LexborNode

# Tags removidas com o conteúdo (R26). Comentários também saem (tag "-comment").
REMOVED_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "iframe",
        "object",
        "embed",
        "head",
        "select",
        "textarea",
    }
)

# Trechos de `style` (sem espaços, em minúsculas) que tornam o elemento oculto (R26).
HIDDEN_STYLES = ("display:none", "visibility:hidden")

# Propriedades que ocultam só quando o valor é zero (R26): `font-size:0.8em` é visível.
ZERO_HIDDEN_PROPERTIES = frozenset({"font-size", "opacity"})

# Teto do texto de um bloco usado só como contexto (R27, R29): evita memória e custo
# proporcionais a blocos aninhados que repetem o mesmo texto.
BLOCK_TEXT_MAX_CHARS = 50_000

# Ancestrais usados como bloco de contexto (R27).
BLOCK_TAGS = frozenset(
    {
        "p",
        "li",
        "td",
        "th",
        "dd",
        "dt",
        "address",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "label",
        "div",
        "section",
        "footer",
        "header",
        "article",
        "body",
    }
)


def parse(html: str) -> LexborHTMLParser:
    """Parseia o HTML; nunca levanta (erro do parser vira documento vazio)."""
    try:
        return LexborHTMLParser(html)
    except Exception:
        return LexborHTMLParser("")


def _children(node: LexborNode) -> list[LexborNode]:
    out: list[LexborNode] = []
    child = node.first_child
    while child is not None:
        out.append(child)
        child = child.next
    return out


_ZERO_RE = re.compile(r"(?:0+\.?0*|\.0+)(?:[a-z]+|%)?")


def _is_zero_value(value: str) -> bool:
    """Verdadeiro para 0, 0.0, .0, 00 seguidos de qualquer unidade (letras ou %)."""
    return _ZERO_RE.fullmatch(value) is not None


def _zero_hides(style: str) -> bool:
    """Verdadeiro se alguma declaração font-size/opacity tem valor zero (R26), em tempo linear."""
    for declaration in style.lower().split(";"):
        name, sep, value = declaration.partition(":")
        if not sep or "".join(name.split()) not in ZERO_HIDDEN_PROPERTIES:
            continue
        if _is_zero_value("".join(value.partition("!")[0].split())):
            return True
    return False


def _hidden_here(node: LexborNode) -> bool:
    """Marca só o próprio nó (sem olhar ancestrais)."""
    if node.tag == "-comment" or node.tag in REMOVED_TAGS:
        return True
    attrs = node.attributes
    if "hidden" in attrs:
        return True
    aria_hidden = attrs.get("aria-hidden")
    if aria_hidden is not None and aria_hidden.strip().lower() == "true":
        return True
    input_type = attrs.get("type")
    if input_type is not None and input_type.strip().lower() == "hidden":
        return True
    style = attrs.get("style")
    if style:
        normalized = "".join(style.split()).lower()
        return any(marker in normalized for marker in HIDDEN_STYLES) or _zero_hides(style)
    return False


def is_hidden(node: LexborNode) -> bool:
    """Verdadeiro se o nó ou algum ancestral é removido ou marcado como oculto (R26)."""
    current: LexborNode | None = node
    while current is not None:
        if _hidden_here(current):
            return True
        current = current.parent
    return False


def prune_hidden(tree: LexborHTMLParser) -> None:
    """Remove da árvore os elementos ocultos e removidos, com seus descendentes (R26)."""
    root = tree.root
    if root is None:
        return
    to_remove: list[LexborNode] = []
    stack = _children(root)
    while stack:
        node = stack.pop()
        if _hidden_here(node):
            to_remove.append(node)
        else:
            stack.extend(_children(node))
    for node in to_remove:
        node.decompose()


def collapse(text: str) -> str:
    """Colapsa sequências de espaços em um espaço e tira as pontas."""
    return " ".join(text.split())


def visible_text_of(root: LexborNode) -> str:
    """Texto dos descendentes de `root` que não estão ocultos, com espaço entre fragmentos."""
    parts: list[str] = []
    stack = list(reversed(_children(root)))
    while stack:
        node = stack.pop()
        if _hidden_here(node):
            continue
        if node.tag == "-text":
            parts.append(node.text(deep=False))
            continue
        stack.extend(reversed(_children(node)))
    return collapse(" ".join(parts))


class TextIndex:
    """Texto visível de qualquer nó, lido numa única descida (sem reler descendentes por bloco).

    Cada nó guarda a faixa dos fragmentos de texto da sua subtree; o texto de um bloco é a junção
    dessa faixa, limitada a BLOCK_TEXT_MAX_CHARS (só serve de contexto; R27, R29).
    """

    def __init__(self, root: LexborNode) -> None:
        self._pieces: list[str] = []
        self._cum: list[int] = [0]  # _cum[i] = caracteres (com separador) antes do fragmento i
        self._ranges: dict[LexborNode, tuple[int, int]] = {}
        starts: dict[LexborNode, int] = {}
        stack: list[tuple[LexborNode, bool]] = [(root, False)]
        while stack:
            node, leaving = stack.pop()
            if leaving:
                self._ranges[node] = (starts[node], len(self._pieces))
                continue
            starts[node] = len(self._pieces)
            if node.tag == "-text":
                piece = collapse(node.text(deep=False))
                if piece:
                    self._pieces.append(piece)
                    self._cum.append(self._cum[-1] + len(piece) + 1)
                self._ranges[node] = (starts[node], len(self._pieces))
                continue
            stack.append((node, True))
            stack.extend((c, False) for c in reversed(_children(node)) if not _hidden_here(c))

    def text(self, node: LexborNode) -> str:
        span = self._ranges.get(node)
        if span is None:
            return visible_text_of(node)[:BLOCK_TEXT_MAX_CHARS]
        lo, hi = span
        end = bisect.bisect_right(self._cum, self._cum[lo] + BLOCK_TEXT_MAX_CHARS, lo, hi + 1) - 1
        joined = " ".join(self._pieces[lo : max(end, min(lo + 1, hi))])
        return joined[:BLOCK_TEXT_MAX_CHARS]


def visible_text(html: str) -> str:
    """Texto visível do `<body>` (R26); sem body, vazio."""
    tree = parse(html)
    prune_hidden(tree)
    body = tree.body
    if body is None:
        return ""
    return collapse(body.text(separator=" "))


def block_text(node: LexborNode) -> str:
    """Texto visível do ancestral mais próximo (ou o próprio nó) em BLOCK_TAGS (R27).

    Sem ancestral da lista, usa o `body`; sem `body`, a raiz do documento.
    """
    current: LexborNode | None = node
    top = node
    while current is not None:
        if current.tag in BLOCK_TAGS:
            return visible_text_of(current)
        top = current
        current = current.parent
    return visible_text_of(top)
