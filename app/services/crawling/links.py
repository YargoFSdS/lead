"""R15–R16: seleção de links relevantes (pura, sem rede).

Só lê o HTML que já foi buscado. Nenhum link é seguido aqui: quem busca é o crawler.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

from selectolax.lexbor import LexborNode

from app.domain.enums import PageKind
from app.providers.http.codes import FetchCode
from app.providers.http.url_guard import GuardedUrl, guard_url
from app.services.contact_extraction.text import collapse, is_hidden, parse

# R15: comprimento máximo da URL de um link (a spec usa 300; guard_url tem o seu, de 2000).
MAX_URL_LENGTH: Final = 300
# R15: só os primeiros links do documento são examinados.
MAX_LINKS_CONSIDERED: Final = 500
# R15: a âncora pontua só com os primeiros caracteres do texto visível.
ANCHOR_MAX_CHARS: Final = 60

# R15: ordem de visita das categorias; HOME nunca é escolhida por link (a home é visitada antes).
VISIT_ORDER: Final = (
    PageKind.CONTACT,
    PageKind.SUPPORT,
    PageKind.ABOUT,
    PageKind.CAREERS,
    PageKind.PRIVACY,
)

_KEYWORDS: Final[dict[PageKind, tuple[str, ...]]] = {
    PageKind.CONTACT: (
        "contato",
        "contatos",
        "fale conosco",
        "faleconosco",
        "entre em contato",
        "onde estamos",
        "contact",
        "contact us",
        "contactus",
    ),
    PageKind.SUPPORT: (
        "atendimento",
        "central de atendimento",
        "sac",
        "suporte",
        "ajuda",
        "ouvidoria",
        "support",
        "help",
        "customer service",
    ),
    PageKind.ABOUT: (
        "sobre",
        "sobre nos",
        "quem somos",
        "a empresa",
        "institucional",
        "nossa historia",
        "about",
        "about us",
        "aboutus",
    ),
    PageKind.CAREERS: (
        "trabalhe conosco",
        "trabalheconosco",
        "carreiras",
        "carreira",
        "vagas",
        "faca parte",
        "junte se a nos",
        "careers",
        "jobs",
        "work with us",
    ),
    PageKind.PRIVACY: (
        "politica de privacidade",
        "privacidade",
        "lgpd",
        "privacy",
        "privacy policy",
    ),
}

# R15: extensões que não são página.
_NOT_PAGE_EXTENSIONS: Final = frozenset(
    {
        "pdf",
        "doc",
        "docx",
        "xls",
        "xlsx",
        "ppt",
        "pptx",
        "zip",
        "rar",
        "jpg",
        "jpeg",
        "png",
        "gif",
        "webp",
        "svg",
        "mp3",
        "mp4",
        "avi",
        "mov",
        "xml",
        "json",
        "css",
        "js",
        "ico",
        "apk",
        "exe",
    }
)

# R15: segmentos do caminho que nunca são páginas a visitar.
_FORBIDDEN_SEGMENTS: Final = frozenset(
    {
        "login",
        "entrar",
        "signin",
        "admin",
        "wp-admin",
        "wp-login.php",
        "carrinho",
        "cart",
        "checkout",
        "minha-conta",
        "account",
        "logout",
        "sair",
        "cdn-cgi",
    }
)

# R15: `-`, `_`, `/` e `.` viram espaço antes de casar as palavras-chave.
_SEPARATORS: Final = str.maketrans({"-": " ", "_": " ", "/": " ", ".": " "})


@dataclass(frozen=True, slots=True)
class SelectedLink:
    url: str
    kind: PageKind


def _normalize(text: str) -> str:
    """Casefold, sem acentos, separadores trocados por espaço e espaços colapsados (R15)."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_marks = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return collapse(without_marks.translate(_SEPARATORS))


_NORMALIZED_KEYWORDS: Final[dict[PageKind, tuple[str, ...]]] = {
    kind: tuple(_normalize(keyword) for keyword in keywords) for kind, keywords in _KEYWORDS.items()
}


def _has_keyword(normalized: str, kind: PageKind) -> bool:
    """Palavra-chave casa como palavra inteira: compara com a sequência delimitada por espaços."""
    padded = f" {normalized} "
    return any(f" {keyword} " in padded for keyword in _NORMALIZED_KEYWORDS[kind])


def _children(node: LexborNode) -> list[LexborNode]:
    out: list[LexborNode] = []
    child = node.first_child
    while child is not None:
        out.append(child)
        child = child.next
    return out


def _visible_text(node: LexborNode) -> str:
    """Texto do elemento sem os descendentes ocultos (R26)."""
    parts: list[str] = []
    stack = list(reversed(_children(node)))
    while stack:
        child = stack.pop()
        if is_hidden(child):
            continue
        if child.tag == "-text":
            parts.append(child.text(deep=False))
            continue
        stack.extend(reversed(_children(child)))
    return collapse(" ".join(parts))


def _anchor_text(node: LexborNode) -> str:
    """Texto visível do `<a>`, ou aria-label/title quando ele é vazio (R15)."""
    text = _visible_text(node)
    if not text:
        attrs = node.attributes
        text = attrs.get("aria-label") or attrs.get("title") or ""
    return collapse(text)[:ANCHOR_MAX_CHARS]


def _stem(path: str) -> str:
    """Caminho sem a extensão do último segmento (R15: a pontuação olha o caminho sem extensão)."""
    head, _, last = path.rpartition("/")
    if "." in last:
        last = last.rpartition(".")[0]
    return f"{head}/{last}"


def _drop_fragment(url: str) -> str:
    return urlunsplit(urlsplit(url)._replace(fragment=""))


def _is_not_page(path: str) -> bool:
    last = path.rpartition("/")[2]
    return "." in last and last.rpartition(".")[2].lower() in _NOT_PAGE_EXTENSIONS


def _has_forbidden_segment(path: str) -> bool:
    return any(segment.casefold() in _FORBIDDEN_SEGMENTS for segment in path.split("/"))


def _guarded_or_none(url: str) -> GuardedUrl | None:
    guarded = guard_url(url)
    return None if isinstance(guarded, FetchCode) else guarded


def _accepted_url(
    node: LexborNode,
    *,
    base_url: str,
    home: GuardedUrl | None,
    site_hosts: frozenset[str],
) -> str | None:
    """URL absoluta do link, ou None quando ele é descartado antes de pontuar (R15, R16)."""
    if is_hidden(node):
        return None
    rel = (node.attributes.get("rel") or "").lower().split()
    if "nofollow" in rel:
        return None
    href = (node.attributes.get("href") or "").strip()
    try:
        url = _drop_fragment(urljoin(base_url, href))
    except ValueError:
        return None
    if len(url) > MAX_URL_LENGTH:
        return None
    guarded = _guarded_or_none(url)
    if guarded is None or guarded.host not in site_hosts or guarded == home:
        return None
    path = unquote(urlsplit(url).path)
    if _is_not_page(path) or _has_forbidden_segment(path):
        return None
    return url


def _scores(url: str, node: LexborNode) -> dict[PageKind, int]:
    """Pontuação do link por categoria: 2 no caminho, 1 só na âncora (R15)."""
    path_text = _normalize(_stem(unquote(urlsplit(url).path)))
    anchor_text = _normalize(_anchor_text(node))
    scores: dict[PageKind, int] = {}
    for kind in VISIT_ORDER:
        if _has_keyword(path_text, kind):
            scores[kind] = 2
        elif _has_keyword(anchor_text, kind):
            scores[kind] = 1
    return scores


def select_relevant_links(
    html: str,
    *,
    base_url: str,
    site_fqdn: str,
    kinds: Sequence[PageKind],
) -> tuple[SelectedLink, ...]:
    """Uma página por categoria pedida, escolhida pelos links da home (R15, R16)."""
    tree = parse(html)
    fqdn = site_fqdn.lower()
    site_hosts = frozenset({fqdn, f"www.{fqdn}"})
    home = _guarded_or_none(base_url)

    # Mesmo URL em várias âncoras: a pontuação de cada categoria é a maior delas.
    scores_by_url: dict[str, dict[PageKind, int]] = {}
    for node in tree.css("a[href]")[:MAX_LINKS_CONSIDERED]:
        url = _accepted_url(node, base_url=base_url, home=home, site_hosts=site_hosts)
        if url is None:
            continue
        merged = scores_by_url.setdefault(url, {})
        for kind, score in _scores(url, node).items():
            merged[kind] = max(merged.get(kind, 0), score)

    # Cada link fica com a categoria de maior pontuação; empate vai para a primeira na ordem.
    # Dentro da categoria: maior pontuação, caminho mais curto, ordem alfabética da URL.
    best: dict[PageKind, tuple[tuple[int, int, str], str]] = {}
    for url, scores in scores_by_url.items():
        candidates = [(kind, scores[kind]) for kind in VISIT_ORDER if kind in scores]
        if not candidates:
            continue
        kind, score = max(candidates, key=lambda item: item[1])
        key = (-score, len(urlsplit(url).path), url)
        if kind not in best or key < best[kind][0]:
            best[kind] = (key, url)

    wanted = set(kinds)
    return tuple(
        SelectedLink(url=best[kind][1], kind=kind)
        for kind in VISIT_ORDER
        if kind in wanted and kind in best
    )
