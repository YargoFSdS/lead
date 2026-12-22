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
_CSS_NUMBER = r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:e[+-]?[0-9]+)?"  # só dígitos ASCII
_CSS_NUMBER_RE = re.compile(_CSS_NUMBER)
_CSS_UNIT_RE = re.compile(r"[a-z%]*")
# Pedaços de uma expressão matemática: função, número com unidade ou pontuação. Varredura
# sequencial (sem retrocesso entre pedaços): linear.
_CSS_EXPR_TOKEN_RE = re.compile(
    rf"(?:-webkit-|-moz-)?(?:calc|min|max|clamp)\(|({_CSS_NUMBER})([a-z%]*)|[\s),+*/-]"
)
_CSS_MATH_START_RE = re.compile(r"(?:-webkit-|-moz-)?(?:calc|min|max|clamp)\(")
_ZERO_BELOW = 0.01  # abaixo disto o valor não é legível: vale como zero (R26)
_FONT_MIN_PX = 1.0  # font-size abaixo de 1px conta como oculto (R26)
_FONT_MIN_PT = 0.75  # 1px = 0,75pt


def _unescape_css(match: re.Match[str]) -> str:
    code = match.group(1)
    if code is None:
        return match.group(2)
    value = int(code, 16)
    return chr(value) if 0 < value <= 0x10FFFF and not 0xD800 <= value <= 0xDFFF else "\ufffd"


def _clean_css(style: str) -> str:
    """Minúsculas, sem comentários e com escapes `\\30 ` resolvidos (como o navegador lê)."""
    return _CSS_ESCAPE_RE.sub(_unescape_css, _CSS_COMMENT_RE.sub("", style)).lower()


def _is_small(number: float, unit: str, prop: str) -> bool:
    """Valor pequeno demais para ler: font-size abaixo de 1px (0,75pt); resto abaixo de 0,01."""
    if prop == "font-size":
        if unit == "px":
            return number < _FONT_MIN_PX
        if unit == "pt":
            return number < _FONT_MIN_PT
    return number < _ZERO_BELOW


def _expression_is_zero(value: str, prop: str) -> bool:
    """`calc/min/max/clamp(...)` em que TODOS os termos são zero; qualquer outra coisa não é."""
    terms: list[tuple[float, str]] = []
    pos = 0
    while pos < len(value):
        match = _CSS_EXPR_TOKEN_RE.match(value, pos)
        if match is None:
            return False  # `var(...)`, `attr(...)`, palavras: não dá para saber
        if match.group(1) is not None:
            terms.append((float(match.group(1)), match.group(2)))
        pos = match.end()
    return bool(terms) and all(n >= 0 and _is_small(n, u, prop) for n, u in terms)


def _hidden_value(value: str, prop: str) -> bool | None:
    """Verdadeiro/falso se o valor oculta; None se é inválido (o navegador ignora a declaração)."""
    value = value.strip()
    if _CSS_MATH_START_RE.match(value):
        return _expression_is_zero(value, prop)
    match = _CSS_NUMBER_RE.match(value)
    if match is None:
        return False
    number = float(match.group())
    if prop == "font-size" and number < 0:
        return None  # font-size negativo é inválido
    return _is_small(number, _CSS_UNIT_RE.match(value, match.end()).group(), prop)  # type: ignore[union-attr]


def _font_shorthand_hidden(value: str) -> bool | None:
    """`font: [estilo] [peso] tamanho[/altura] família`: o tamanho é o primeiro número com unidade
    (ou o zero sem unidade); um número inteiro sem unidade e diferente de zero é peso."""
    for token in value.split():
        head = token.partition("/")[0]
        match = _CSS_NUMBER_RE.match(head)
        if match is None:
            if _CSS_MATH_START_RE.match(head):
                return _hidden_value(head, "font-size")
            continue
        if head == match.group() and float(head) != 0:
            continue  # peso (700): segue procurando o tamanho
        return _hidden_value(head, "font-size")
    return False


def _zero_hides(style: str) -> bool:
    """Verdadeiro se, depois da cascata, font-size/opacity/font ficam ilegíveis (R26); linear.

    Vale a última declaração; `!important` só perde para outro `!important` posterior; valor
    inválido é ignorado. `font` e `font-size` disputam o mesmo tamanho.
    """
    state: dict[str, tuple[bool, bool]] = {}  # chave -> (oculto, importante)
    for declaration in style.split(";"):
        name, sep, value = declaration.partition(":")
        if not sep:
            continue
        name = "".join(name.split())
        value, bang, flag = value.partition("!")
        important = bool(bang) and flag.strip().startswith("important")
        key = "size" if name in ("font-size", "font") else name
        if name == "font-size":
            hidden = _hidden_value(value, "font-size")
        elif name == "opacity":
            hidden = _hidden_value(value, "opacity")
        elif name == "font":
            hidden = _font_shorthand_hidden(value)
        else:
            continue
        if hidden is None:
            continue
        previous = state.get(key)
        if previous is not None and previous[1] and not important:
            continue
        state[key] = (hidden, important)
    return any(hidden for hidden, _ in state.values())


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
