"""Teto de estrutura do HTML (spec 04 R29), em duas camadas.

1. `is_oversized` olha o texto antes do parse. É uma estimativa conservadora e de custo linear:
   conta TODO `<` seguido de letra, `/`, `!` ou `?` como tag (sem pular comentário, script, style
   nem atributo, que o parser real pode tratar de outro jeito), nunca devolve False por "fim não
   encontrado" e só procura `>` numa janela curta. Quem engana a estimativa para menos ainda cai
   na camada 2.
2. `parse_html` mede a árvore real depois do parse (nós e profundidade, descida iterativa) e
   recusa acima do teto, antes de qualquer percurso em Python.

A camada 1 só recusa quando a estimativa conservadora E uma estimativa tolerante concordam. A
tolerante modela o que o parser faz de fato (pula script/style/comentário e texto bruto, fecha
`<li>`/`<p>`/`<td>`/`<tr>`/`<a>` irmãos, ignora fechamentos órfãos, não acumula filhos folha de
SVG), então JSON em linha com `<\\/div>`, tabela antiga `<td><font>` sem `</font>` e similares
passam. O que a tolerante deixar passar é pego pela camada 2, pelo limite de memória e pelo prazo
do worker. Conteúdo de `<template>` NÃO é pulado: o parser gasta tempo nele (79 mil `<div>`
aninhados levam ~10 s) e a camada 2 o conta.

Calibração: página real grande (diretório de 2.600 filiais) tem ~47 mil tags (aberturas mais
fechamentos) e ~25 mil nós; o teto de 80 mil tags e 150 mil nós deixa folga e ainda é barato.
Reconstrução de elementos de formatação (`<b>` abertos + muitos `<p>`) multiplica nós por
`abertos`; o orçamento abaixo limita essa multiplicação. O trabalho pesado roda ainda num processo
filho com limite de memória e de tempo (`html_worker.py`).
"""

from __future__ import annotations

import re
from typing import Final

from selectolax.lexbor import LexborHTMLParser

MAX_TAGS: Final = 80_000  # todo `<` seguido de letra, `/`, `!` ou `?` (abertura ou fechamento)
MAX_DEPTH: Final = 1024  # profundidade estimada de aninhamento (superestima)
MAX_FORMATTING_BUDGET: Final = 250_000  # soma, por tag, dos elementos de formatação abertos
MAX_NODES: Final = 150_000  # nós reais depois do parse
# Profundidade real depois do parse. Site antigo aninhado chega a ~650; em SVG, 1.100 folhas
# (`<use>`) sem fechar viram uma cadeia de 1.100 níveis e a estimativa tolerante as deixa passar.
MAX_TREE_DEPTH: Final = 2048
_OPEN_TAG_RE: Final = re.compile(r"<[A-Za-z]")
GT_WINDOW: Final = 4096  # janela da busca de `>` (só em contexto SVG/MathML)

_TAG_RE: Final = re.compile(r"<(?:(/?)([A-Za-z][^\s/>]*)|[/!?])")

# Elementos de formatação: o parser os reconstrói a cada bloco novo enquanto estiverem abertos.
_FORMATTING: Final = frozenset(
    [
        "a",
        "b",
        "big",
        "code",
        "em",
        "font",
        "i",
        "nobr",
        "s",
        "small",
        "strike",
        "strong",
        "tt",
        "u",
    ]
)
_VOID: Final = frozenset(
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
    ]
)
# Fecham ou se encaixam sem aninhar na prática; não contam para a profundidade.
_NO_DEPTH: Final = _VOID | frozenset(
    ["p", "li", "dt", "dd", "tr", "td", "th", "thead", "tbody", "tfoot", "option", "optgroup"]
)
_FOREIGN_ROOTS: Final = frozenset({"svg", "math"})
# Em conteúdo estrangeiro estas tags saem dele: `<div/>` nunca fecha sozinha.
_BREAKOUT: Final = frozenset(
    [
        "b",
        "big",
        "blockquote",
        "body",
        "br",
        "center",
        "code",
        "dd",
        "div",
        "dl",
        "dt",
        "em",
        "embed",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "head",
        "hr",
        "i",
        "img",
        "li",
        "listing",
        "menu",
        "meta",
        "nobr",
        "ol",
        "p",
        "pre",
        "ruby",
        "s",
        "small",
        "span",
        "strong",
        "strike",
        "sub",
        "sup",
        "table",
        "tt",
        "u",
        "ul",
        "var",
    ]
)


class HtmlTooLarge(Exception):
    """A estrutura do HTML passa do teto (R29); nada foi percorrido."""


# --- estimativa tolerante -------------------------------------------------------------------

_TOL_TOKEN: Final = re.compile(r"<!--|<(/?)([A-Za-z][^\s/>]*)|<[/!?]")
# Resto de uma tag de abertura até o `>`, como o tokenizador do HTML: um nome de atributo começa em
# qualquer caractere (até `=`) e só depois de um nome e do `=` as aspas abrem valor (`<x =">` fecha
# no `>`). Quantificadores possessivos: sem retrocesso, linear mesmo sem `>` no fim.
_TOL_TAG_REST: Final = re.compile(
    r"""(?:[\s/]++|[^\s/>][^\s/>=]*+(?:\s*+=\s*+(?:"[^"]*+"|'[^']*+'|[^\s>"'][^\s>]*+|(?=>))|(?!\s*+=)))*+>"""
)
_TOL_COMMENT_END: Final = re.compile(r"--!?>")
_RAW_TEXT: Final = {
    name: re.compile(f"</{name}", re.IGNORECASE)
    for name in ("script", "style", "textarea", "title", "xmp", "iframe", "noembed", "noframes")
}
_SVG_LEAF: Final = frozenset(
    [
        "animate",
        "circle",
        "ellipse",
        "image",
        "line",
        "path",
        "polygon",
        "polyline",
        "rect",
        "set",
        "stop",
        "use",
    ]
)
_SCOPE: Final = frozenset(
    [
        *("table", "template", "svg", "math", "ul", "ol", "dl", "select"),
        *("tbody", "thead", "tfoot", "td", "th", "tr", "caption"),
    ]
)
# nome -> (irmãos que ele fecha, elementos que param a busca). Busca limitada a SIBLING_SCAN.
_SIBLINGS: Final[dict[str, tuple[frozenset[str], frozenset[str]]]] = {
    "li": (frozenset(["li"]), _SCOPE),
    "p": (frozenset(["p"]), _SCOPE),
    "dt": (frozenset(["dt", "dd"]), _SCOPE),
    "dd": (frozenset(["dt", "dd"]), _SCOPE),
    "option": (frozenset(["option"]), _SCOPE),
    "td": (frozenset(["td", "th"]), _SCOPE),
    "th": (frozenset(["td", "th"]), _SCOPE),
    "tr": (frozenset(["tr"]), _SCOPE - {"td", "th", "tr"}),
}
SIBLING_SCAN: Final = 32


def _rest_exceeds(html: str, pos: int, tags: int) -> bool:
    """Fim não encontrado: não confia na leitura do parser; mede o que sobra de forma conservadora.

    Se a regex discordar do parser real, uma página hostil não escapa do teto por aqui. Só roda
    uma vez por página (a estimativa termina aqui).
    """
    return tags + html.count("<", pos) > MAX_TAGS or _strict_exceeds(html[pos:])


def _tolerant_exceeds(html: str) -> bool:
    """Estimativa que imita o parser; verdadeira se ainda assim passa de algum teto. Linear."""
    stack: list[str] = []
    count: dict[str, int] = {}
    fmt = budget = tags = pos = 0

    def pop_through(name: str) -> None:
        nonlocal fmt
        while stack:
            top = stack.pop()
            count[top] -= 1
            if top in _FORMATTING:
                fmt -= 1
            if top == name:
                return

    while True:
        m = _TOL_TOKEN.search(html, pos)
        if m is None:
            return False
        tags += 1
        if tags > MAX_TAGS:
            return True
        if m.group(0) == "<!--":
            start = m.end()
            if html.startswith(">", start):
                pos = start + 1
            elif html.startswith("->", start):
                pos = start + 2
            else:
                end = _TOL_COMMENT_END.search(html, start)
                if (
                    end is None
                ):  # comentário sem fim: o resto seria comentário, se o parser concordar
                    return _rest_exceeds(html, start, tags)
                pos = end.end()
            continue
        name = m.group(2)
        if name is None:  # `<!doctype`, `<?x`, `</` sem letra: comentário "falso" até o `>`
            gt = html.find(">", m.end())
            if gt < 0:
                return _rest_exceeds(html, m.end(), tags)
            pos = gt + 1
            continue
        name = name.lower()
        if m.group(1):  # fechamento
            pos = m.end()
            if count.get(name, 0) > 0:
                pop_through(name)
            continue
        rest = _TOL_TAG_REST.match(html, m.end())
        if rest is None:  # tag sem `>`: o parser descartaria o resto, se concordar com a regex
            return _rest_exceeds(html, m.end(), tags)
        pos = rest.end()
        foreign = count.get("svg", 0) + count.get("math", 0) > 0
        if not foreign and name in _RAW_TEXT:
            end_raw = _RAW_TEXT[name].search(html, pos)
            if end_raw is None:  # texto bruto sem fim engole o resto, se o parser concordar
                return _rest_exceeds(html, pos, tags)
            pos = end_raw.start()
            continue
        if name not in _FORMATTING:
            budget += fmt
            if budget > MAX_FORMATTING_BUDGET:
                return True
        if name in _VOID:
            continue
        in_foreign = (foreign or name in _FOREIGN_ROOTS) and name not in _BREAKOUT
        if in_foreign and (html[pos - 2] == "/" or (foreign and name in _SVG_LEAF)):
            continue  # `<path/>` fecha sozinha; folha sem fechamento não acumula
        if name == "a" and count.get("a", 0) > 0:
            pop_through("a")
        elif name in _SIBLINGS and any(count.get(n, 0) for n in _SIBLINGS[name][0]):
            group, barriers = _SIBLINGS[name]
            for i in range(len(stack) - 1, max(len(stack) - 1 - SIBLING_SCAN, -1), -1):
                if stack[i] in group:
                    while len(stack) > i:
                        top = stack.pop()
                        count[top] -= 1
                        if top in _FORMATTING:
                            fmt -= 1
                    break
                if stack[i] in barriers:
                    break
        stack.append(name)
        count[name] = count.get(name, 0) + 1
        if name in _FORMATTING:
            fmt += 1
        if len(stack) > MAX_DEPTH:
            return True


def is_oversized(html: str) -> bool:
    """Verdadeiro se a estimativa pré-parse (conservadora E tolerante) passa de algum teto."""
    return _strict_exceeds(html) and _tolerant_exceeds(html)


def _strict_exceeds(html: str) -> bool:
    """Estimativa conservadora: conta tudo como tag. Linear; nunca levanta."""
    tags = depth = fmt_open = budget = foreign = 0
    opened: dict[str, int] = {}
    for m in _TAG_RE.finditer(html):
        tags += 1
        if tags > MAX_TAGS:
            return True
        name = m.group(2)
        if name is None:
            continue  # `<!`, `<?`, `</` sem letra: contam como tag, nada mais
        name = name.lower()
        if m.group(1):  # fechamento
            if opened.get(name, 0) > 0:
                opened[name] -= 1
                if name in _FORMATTING:
                    fmt_open -= 1
                if name in _FOREIGN_ROOTS:
                    foreign -= 1
                depth -= 1
            continue
        if name not in _FORMATTING:
            budget += fmt_open
            if budget > MAX_FORMATTING_BUDGET:
                return True
        if name in _NO_DEPTH:
            continue
        if (foreign or name in _FOREIGN_ROOTS) and name not in _BREAKOUT:
            gt = html.find(">", m.end(), m.end() + GT_WINDOW)
            if gt > 0 and html[gt - 1] == "/":
                continue  # `<path/>` em SVG/MathML fecha sozinha
        opened[name] = opened.get(name, 0) + 1
        depth += 1
        if name in _FORMATTING:
            fmt_open += 1
        if name in _FOREIGN_ROOTS:
            foreign += 1
        if depth > MAX_DEPTH:
            return True
    return False


def tree_exceeds_limits(tree: LexborHTMLParser) -> bool:
    """Mede nós e profundidade reais numa descida iterativa; para ao passar do teto."""
    root = tree.root
    if root is None:
        return False
    nodes = 0
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        nodes += 1
        if node.tag == "template":
            # o conteúdo do template não é filho na árvore; conta as aberturas na serialização
            nodes += len(_OPEN_TAG_RE.findall(node.html or ""))
        if nodes > MAX_NODES or depth > MAX_TREE_DEPTH:
            return True
        child = node.child
        while child is not None:
            stack.append((child, depth + 1))
            child = child.next
    return False


def parse_html(html: str) -> LexborHTMLParser:
    """Parseia com os dois tetos; levanta `HtmlTooLarge` (R29), inclusive se o parser falhar."""
    if is_oversized(html):
        raise HtmlTooLarge
    try:
        tree = LexborHTMLParser(html)
    except Exception as exc:  # falta de memória ou erro do parser: a página vira oversized
        raise HtmlTooLarge from exc
    if tree_exceeds_limits(tree):
        raise HtmlTooLarge
    return tree
