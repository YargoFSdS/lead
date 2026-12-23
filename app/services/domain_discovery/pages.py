"""Leitura das páginas de identidade (spec 03, R12, R14)."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urljoin, urlsplit, urlunsplit

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.core.normalize import registrable_domain
from app.domain.enums import FetchStatus
from app.domain.fetching import is_retryable
from app.domain.models import FetchedPage
from app.domain.ports import PageFetcher
from app.services.domain_discovery.heuristic import normalize_name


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


_CATEGORY_TERMS: tuple[tuple[PageKind, tuple[str, ...]], ...] = (
    (PageKind.CONTACT, ("contato", "fale conosco", "faleconosco", "contact", "atendimento")),
    (PageKind.ABOUT, ("sobre", "quem somos", "quemsomos", "institucional", "a empresa", "about")),
    (PageKind.PRIVACY, ("privacidade", "privacy", "lgpd")),
)
_NORMALIZED_TERMS: tuple[tuple[PageKind, tuple[str, ...]], ...] = tuple(
    (kind, tuple(" ".join(normalize_name(term)) for term in terms))
    for kind, terms in _CATEGORY_TERMS
)


def _clean_url(url: str) -> str:
    """URL sem query nem fragmento."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _category_of(path: str, link_text: str) -> PageKind | None:
    haystack = " ".join((" ".join(normalize_name(path)), " ".join(normalize_name(link_text))))
    for kind, terms in _NORMALIZED_TERMS:
        if any(term in haystack for term in terms):
            return kind
    return None


def find_identity_links(html: str, base_url: str) -> list[tuple[PageKind, str]]:
    """No máximo um link por categoria, do mesmo domínio registrável, na ordem do documento."""
    base_domain = registrable_domain(base_url)
    if not html or base_domain is None:
        return []
    found: dict[PageKind, str] = {}
    for node in LexborHTMLParser(html).css("a[href]"):
        href = (node.attributes.get("href") or "").strip()
        if not href or href.startswith("#"):
            continue
        absolute = urljoin(base_url, href)
        parts = urlsplit(absolute)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            continue
        if registrable_domain(absolute) != base_domain:
            continue
        kind = _category_of(parts.path, node.text())
        if kind is None or kind in found:
            continue
        found[kind] = urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))
    return [(kind, found[kind]) for kind in PageKind if kind in found]


def _readable(fetched: FetchedPage) -> bool:
    return fetched.status is FetchStatus.OK and bool(fetched.text) and not fetched.needs_js


async def read_home(
    fetcher: PageFetcher, fqdn: str, *, host: str | None = None, allow_http_retry: bool
) -> HomeRead:
    domain = host or fqdn
    fetched = await fetcher.fetch(f"https://{domain}/")
    if allow_http_retry and fetched.status is FetchStatus.NETWORK_ERROR:
        fetched = await fetcher.fetch(f"http://{domain}/")
    if _readable(fetched) and fetched.text is not None:
        page = IdentityPage(
            kind=PageKind.HOME,
            url=_clean_url(fetched.final_url),
            text=extract_visible_text(fetched.text),
        )
        return HomeRead(
            status=ReadStatus.READ,
            page=page,
            final_url=fetched.final_url,
            fetch_status=fetched.status,
            needs_js=False,
            retry_after_seconds=None,
            html=fetched.text,
        )
    if is_retryable(fetched.status, fetched.http_status):
        return HomeRead(
            status=ReadStatus.TRANSIENT,
            page=None,
            final_url=fetched.final_url,
            fetch_status=fetched.status,
            needs_js=fetched.needs_js,
            retry_after_seconds=fetched.retry_after_seconds,
        )
    return HomeRead(
        status=ReadStatus.UNREADABLE,
        page=None,
        final_url=fetched.final_url,
        fetch_status=fetched.status,
        needs_js=fetched.needs_js,
        retry_after_seconds=None,
    )


async def read_secondary(
    fetcher: PageFetcher,
    home: HomeRead,
    *,
    max_pages: int,
    stop: Callable[[PageText], bool],
) -> tuple[IdentityPage, ...]:
    if home.status is not ReadStatus.READ or home.html is None or home.final_url is None:
        return ()
    budget = max_pages - 1  # a home já conta
    pages: list[IdentityPage] = []
    fetches = 0
    for kind, url in find_identity_links(home.html, home.final_url):
        if fetches >= budget:
            break
        fetches += 1
        fetched = await fetcher.fetch(url)
        if not _readable(fetched) or fetched.text is None:
            continue
        page = IdentityPage(
            kind=kind,
            url=_clean_url(fetched.final_url),
            text=extract_visible_text(fetched.text),
        )
        pages.append(page)
        if stop(page.text):
            break
    return tuple(pages)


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
