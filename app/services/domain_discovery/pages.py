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

# Critério de font-size/opacity portado da spec 04 R26 (T4 text.py), sem importá-lo.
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
        css = _clean_css(style)
        compact = "".join(css.split())
        return any(m in compact for m in _HIDDEN_STYLES) or _zero_hides(css)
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


# R12: falhas de rede da home no FQDN canônico que pedem a tentativa em `www.` (spec 03 R12).
_WWW_RETRY_STATUSES = frozenset({FetchStatus.NETWORK_ERROR, FetchStatus.TIMEOUT})


async def _fetch_home(
    fetcher: PageFetcher, fqdn: str, domain: str, *, allow_http_retry: bool
) -> FetchedPage:
    """Home do candidato: `https` no domínio pedido, `www.` (R12) e, se cabe, `http` (D3-2).

    O `www.` só vale se for `OK`; qualquer outro resultado é ignorado e segue o fluxo antigo.
    """
    first = await fetcher.fetch(f"https://{domain}/")
    if domain == fqdn and first.status in _WWW_RETRY_STATUSES:
        www = await fetcher.fetch(f"https://www.{fqdn}/")
        if www.status is FetchStatus.OK:
            return www
    if allow_http_retry and first.status is FetchStatus.NETWORK_ERROR:
        return await fetcher.fetch(f"http://{domain}/")
    return first


async def read_home(
    fetcher: PageFetcher, fqdn: str, *, host: str | None = None, allow_http_retry: bool
) -> HomeRead:
    domain = host or fqdn
    fetched = await _fetch_home(fetcher, fqdn, domain, allow_http_retry=allow_http_retry)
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
