"""Texto visível e blocos de texto (spec 04 R26, R27; plano, desenho interno).

Usa o parser lexbor (`selectolax.lexbor`); o módulo `selectolax.parser` da versão instalada
levanta ImportError de propósito.
"""

from __future__ import annotations

import bisect
import re

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.providers.http.html_structure import parse_html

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
    """Parseia o HTML com os tetos de estrutura (R29); `HtmlTooLarge` se passar deles.

    Erro do parser vira documento vazio.
    """
    return parse_html(html)


def _children(node: LexborNode) -> list[LexborNode]:
    out: list[LexborNode] = []
    child = node.first_child
    while child is not None:
        out.append(child)
        child = child.next
    return out


_CSS_COMMENT_RE = re.compile(r"/\*.*?(?:\*/|$)", re.DOTALL)  # sem fechamento vai até o fim
_CSS_ESCAPE_RE = re.compile(r"\\(?:([0-9a-fA-F]{1,6})[ \t\n\r\f]?|(.))", re.DOTALL)
_CSS_NUMBER_RE = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?")
_ZERO_BELOW = 0.01  # abaixo disto o texto não é legível: vale como zero (R26)


def _unescape_css(match: re.Match[str]) -> str:
    code = match.group(1)
    if code is None:
        return match.group(2)
    value = int(code, 16)
    return chr(value) if 0 < value <= 0x10FFFF and not 0xD800 <= value <= 0xDFFF else "\ufffd"


def _clean_css(style: str) -> str:
    """Minúsculas, sem comentários e com escapes `\\30 ` resolvidos (como o navegador lê)."""
    return _CSS_ESCAPE_RE.sub(_unescape_css, _CSS_COMMENT_RE.sub("", style)).lower()


def _is_zero_value(value: str) -> bool:
    """Verdadeiro se o número do início do valor é menor que 0,01 (`0`, `+0`, `0e0px`, `1e-9`).

    `calc(` é aberto e só o primeiro operando é lido (`calc(0px)` zera; `calc(1px + 0px)` não).
    """
    value = value.strip()
    while value.startswith("calc("):
        value = value[5:].lstrip()
    match = _CSS_NUMBER_RE.match(value)
    return match is not None and float(match.group()) < _ZERO_BELOW


def _font_shorthand_size_is_zero(value: str) -> bool:
    """`font: [estilo] [peso] tamanho[/altura] família`: o tamanho é o primeiro número com unidade
    (ou o zero sem unidade); um número inteiro sem unidade e diferente de zero é peso."""
    for token in value.split():
        head = token.partition("/")[0]
        match = _CSS_NUMBER_RE.match(head)
        if match is None:
            if head.startswith("calc("):
                return _is_zero_value(head)
            continue
        if head == match.group() and float(head) != 0:
            continue  # peso (700): segue procurando o tamanho
        return float(match.group()) < _ZERO_BELOW
    return False


def _zero_hides(style: str) -> bool:
    """Verdadeiro se alguma declaração font-size/opacity/font tem valor zero (R26); linear."""
    for declaration in style.split(";"):
        name, sep, value = declaration.partition(":")
        if not sep:
            continue
        name = "".join(name.split())
        value = value.partition("!")[0]
        if name in ZERO_HIDDEN_PROPERTIES and _is_zero_value(value):
            return True
        if name == "font" and _font_shorthand_size_is_zero(value):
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
        css = _clean_css(style)
        normalized = "".join(css.split())
        return any(marker in normalized for marker in HIDDEN_STYLES) or _zero_hides(css)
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

    def visible(self, node: LexborNode) -> bool:
        """Verdadeiro se o nó foi alcançado sem passar por elemento oculto ou removido (R26)."""
        return node in self._ranges

    def text(self, node: LexborNode, limit: int = BLOCK_TEXT_MAX_CHARS) -> str:
        """Primeiros `limit` caracteres do texto visível do nó (custo proporcional ao corte)."""
        span = self._ranges.get(node)
        if span is None:
            return visible_text_of(node)[:limit]
        lo, hi = span
        # Primeiro fragmento que cruza o corte; entra inteiro e o `[:limit]` final apara.
        stop = min(bisect.bisect_right(self._cum, self._cum[lo] + limit, lo, hi + 1), hi)
        return " ".join(self._pieces[lo:stop])[:limit]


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
