"""Leitura das páginas de identidade (spec 03, R12, R14)."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.domain.enums import FetchStatus
from app.domain.ports import PageFetcher


class PageKind(StrEnum):
    HOME = "HOME"
    CONTACT = "CONTACT"
    ABOUT = "ABOUT"
    PRIVACY = "PRIVACY"


@dataclass(frozen=True, slots=True)
class PageText:
    title: str
    site_name: str
    headings: tuple[str, ...]
    body: str


def plain_text(text: PageText) -> str:
    """Título, nome do site e corpo, com espaços colapsados (entrada de R15 e R17)."""
    return " ".join(" ".join((text.title, text.site_name, text.body)).split())


@dataclass(frozen=True, slots=True)
class IdentityPage:
    kind: PageKind
    url: str  # final_url sem query nem fragmento
    text: PageText


class ReadStatus(StrEnum):
    READ = "READ"
    UNREADABLE = "UNREADABLE"
    TRANSIENT = "TRANSIENT"


@dataclass(frozen=True, slots=True)
class HomeRead:
    status: ReadStatus
    page: IdentityPage | None
    final_url: str | None
    fetch_status: FetchStatus
    needs_js: bool
    retry_after_seconds: float | None
    html: str | None = field(default=None, repr=False)


# R14: mesma lista da spec 04 R26 (segunda implementação, sem importar a T4).
_REMOVED_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "template",
        "svg",
        "iframe",
        "object",
        "embed",
        "select",
        "textarea",
        "-comment",
    }
)
_HIDDEN_STYLES = ("display:none", "visibility:hidden")
_NUMBER_RE = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)")


def _zero_declared(style: str) -> bool:
    for declaration in style.split(";"):
        name, sep, value = declaration.partition(":")
        if not sep or "".join(name.split()) not in ("font-size", "opacity"):
            continue
        match = _NUMBER_RE.match(value.strip())
        if match is not None and float(match.group()) == 0:
            return True
    return False


def _hidden_here(node: LexborNode) -> bool:
    tag = node.tag
    if tag in _REMOVED_TAGS:
        return True
    attrs = node.attributes
    if "hidden" in attrs:
        return True
    if (attrs.get("aria-hidden") or "").strip().lower() == "true":
        return True
    if (attrs.get("type") or "").strip().lower() == "hidden":
        return True
    style = attrs.get("style")
    if style:
        style = style.lower()
        compact = "".join(style.split())
        return any(m in compact for m in _HIDDEN_STYLES) or _zero_declared(style)
    return False


def _children(node: LexborNode) -> list[LexborNode]:
    out: list[LexborNode] = []
    child = node.child
    while child is not None:
        out.append(child)
        child = child.next
    return out


def _visible_text(root: LexborNode) -> str:
    """Texto dos descendentes de `root` não ocultos, com espaço entre fragmentos."""
    parts: list[str] = []
    stack = list(reversed(_children(root)))
    while stack:
        node = stack.pop()
        if _hidden_here(node):
            continue
        if node.tag == "-text":
            parts.append(node.text_content or "")
        else:
            stack.extend(reversed(_children(node)))
    return " ".join(" ".join(parts).split())


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _inside_hidden(node: LexborNode) -> bool:
    current: LexborNode | None = node
    while current is not None:
        if _hidden_here(current):
            return True
        current = current.parent
    return False


def extract_visible_text(html: str) -> PageText:
    if not html:
        return PageText(title="", site_name="", headings=(), body="")
    tree = LexborHTMLParser(html)
    title = ""
    for node in tree.css("title"):
        if not _inside_hidden(node):
            title = _collapse(node.text())
            break
    site_name = ""
    for meta in tree.css("meta"):
        if (meta.attributes.get("property") or "") == "og:site_name" and not _inside_hidden(meta):
            site_name = _collapse(meta.attributes.get("content") or "")
            break
    body_node = tree.body
    if body_node is None:
        return PageText(title=title, site_name=site_name, headings=(), body="")
    headings = tuple(
        text for h in body_node.css("h1") if not _inside_hidden(h) and (text := _visible_text(h))
    )
    return PageText(
        title=title, site_name=site_name, headings=headings, body=_visible_text(body_node)
    )


def find_identity_links(html: str, base_url: str) -> list[tuple[PageKind, str]]:
    raise NotImplementedError("T3: find_identity_links")


async def read_home(
    fetcher: PageFetcher, fqdn: str, *, host: str | None = None, allow_http_retry: bool
) -> HomeRead:
    raise NotImplementedError("T3: read_home")


async def read_secondary(
    fetcher: PageFetcher,
    home: HomeRead,
    *,
    max_pages: int,
    stop: Callable[[PageText], bool],
) -> tuple[IdentityPage, ...]:
    raise NotImplementedError("T3: read_secondary")


__all__ = [
    "HomeRead",
    "IdentityPage",
    "PageKind",
    "PageText",
    "ReadStatus",
    "extract_visible_text",
    "find_identity_links",
    "plain_text",
    "read_home",
    "read_secondary",
]
