"""R18: página que depende de JavaScript (pura)."""

from __future__ import annotations

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.providers.http.html_structure import is_oversized

NEEDS_JS_MIN_VISIBLE_CHARS = 200

_NON_VISIBLE_TAGS = frozenset({"script", "style", "noscript", "template", "svg"})
_APP_ROOT_SELECTORS = (
    "#root",
    "#app",
    "#__next",
    "#__nuxt",
    "#q-app",
    "app-root",
    "[ng-app]",
    "[data-reactroot]",
    "[data-server-rendered]",
)
_SCRIPT_SIGNAL_COUNT = 3


def page_needs_js(html: str) -> bool:
    """Diz se a página depende de JavaScript para mostrar conteúdo (R18)."""
    if is_oversized(html):
        return False  # R29: estrutura acima do teto; nem faz o parse
    tree = LexborHTMLParser(html)
    has_signal = (
        _has_noscript_javascript(tree)
        or _has_empty_app_root(tree)
        or len(tree.css("script")) >= _SCRIPT_SIGNAL_COUNT
    )
    if not has_signal:
        return False
    body = tree.body
    visible = _visible_text(body) if body is not None else ""
    visible_chars = sum(1 for char in visible if not char.isspace())
    return visible_chars < NEEDS_JS_MIN_VISIBLE_CHARS


def _has_noscript_javascript(tree: LexborHTMLParser) -> bool:
    return any("javascript" in (node.html or "").lower() for node in tree.css("noscript"))


def _has_empty_app_root(tree: LexborHTMLParser) -> bool:
    for selector in _APP_ROOT_SELECTORS:
        for node in tree.css(selector):
            if not _visible_text(node).strip():
                return True
    return False


def _visible_text(node: LexborNode) -> str:
    """Texto do nó sem o conteúdo de `_NON_VISIBLE_TAGS` (comentários ficam de fora)."""
    parts: list[str] = []
    pending: list[LexborNode] = [node]
    while pending:
        current = pending.pop()
        child = current.child
        while child is not None:
            tag = child.tag
            if tag == "-text":
                parts.append(child.text_content or "")
            elif tag not in _NON_VISIBLE_TAGS and tag != "-comment":
                pending.append(child)
            child = child.next
    return "".join(parts)
