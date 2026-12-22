"""R1-R3: validação sintática da URL (pura)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Final, Literal
from urllib.parse import urlsplit

from app.providers.http.codes import FetchCode

MAX_REDIRECTS: Final = 3
ALLOWED_PORTS: Final = frozenset({80, 443})

MAX_URL_LENGTH: Final = 2000
MAX_HOST_LENGTH: Final = 253
MAX_LABEL_LENGTH: Final = 63
_BLOCKED_SUFFIXES: Final = (
    "localhost",
    "local",
    "internal",
    "intranet",
    "lan",
    "home",
    "corp",
    "home.arpa",
    "localdomain",
    "test",
    "invalid",
    "onion",
    "arpa",
)
_LABEL_RE: Final = re.compile(r"[a-z0-9_-]+")
# pontos ideográficos que o IDNA trata como separador de rótulo
_DOT_VARIANTS: Final = str.maketrans({"\u3002": ".", "\uff0e": ".", "\uff61": "."})


@dataclass(frozen=True, slots=True)
class GuardedUrl:
    scheme: Literal["http", "https"]
    host: str
    port: Literal[80, 443]
    path_and_query: str


def _has_forbidden_char(url: str) -> bool:
    """Espaço (qualquer Unicode) ou caractere de controle (inclui C0, DEL, C1)."""
    return any(ch.isspace() or unicodedata.category(ch) == "Cc" for ch in url)


def _normalize_host(raw: str) -> str | FetchCode:
    """Minúsculas, ponto final removido, IDNA por rótulo; recusa pelas regras de R3."""
    host = raw.translate(_DOT_VARIANTS).lower()
    host = host.removesuffix(".")
    if not host:
        return FetchCode.INVALID_URL
    if len(host) > MAX_HOST_LENGTH:
        return FetchCode.HOST_NOT_ALLOWED
    labels: list[str] = []
    for label in host.split("."):
        if not label or len(label) > MAX_LABEL_LENGTH:
            return FetchCode.HOST_NOT_ALLOWED
        if not label.isascii():
            try:
                label = label.encode("idna").decode("ascii")
            except UnicodeError:
                return FetchCode.INVALID_URL
        labels.append(label)
    return ".".join(labels)


def _host_refusal(host: str) -> FetchCode | None:
    """R3 sobre o host já em ASCII; None quando é um nome aceitável."""
    labels = host.split(".")
    if len(host) > MAX_HOST_LENGTH or any(
        not label or len(label) > MAX_LABEL_LENGTH or _LABEL_RE.fullmatch(label) is None
        for label in labels
    ):
        return FetchCode.HOST_NOT_ALLOWED
    if len(labels) < 2:
        return FetchCode.HOST_NOT_ALLOWED
    last = labels[-1]
    if last.isdigit() or last.startswith("0x"):
        return FetchCode.HOST_NOT_ALLOWED
    # ipaddress.ip_address(host) aceito implica último rótulo só de dígitos (IPv4) ou ":" (IPv6,
    # já barrado pelo conjunto de caracteres): coberto pelas checagens acima.
    if any(host == s or host.endswith("." + s) for s in _BLOCKED_SUFFIXES):
        return FetchCode.HOST_NOT_ALLOWED
    return None


def _has_encoded_separator(path: str) -> bool:
    """ "%2f", "%5c" (qualquer caixa) ou "\\": o servidor pode lê-los como "/" e burlar o robots."""
    lowered = path.lower()
    return "\\" in path or "%2f" in lowered or "%5c" in lowered


def remove_dot_segments(path: str) -> str:
    """RFC 3986 5.2.4 (também para "%2e"): robots, final_url e o fio usam a mesma string."""
    segments = path.split("/")[1:]
    out: list[str] = []
    for index, segment in enumerate(segments):
        norm = segment.lower().replace("%2e", ".")
        if norm in (".", ".."):
            if norm == ".." and out:
                out.pop()
            if index == len(segments) - 1:
                out.append("")
        else:
            out.append(segment)
    return "/" + "/".join(out)


def guard_url(url: str) -> GuardedUrl | FetchCode:
    """Valida a URL sem rede. Ordem: esquema, credenciais, host, porta. Nunca levanta."""
    if not url.strip() or len(url) > MAX_URL_LENGTH or _has_forbidden_char(url):
        return FetchCode.INVALID_URL
    try:
        url.encode("utf-8")
        parts = urlsplit(url)
    except (ValueError, UnicodeEncodeError):
        return FetchCode.INVALID_URL
    scheme = parts.scheme
    guarded_scheme: Literal["http", "https"]
    default_port: Literal[80, 443]
    if scheme == "http":
        guarded_scheme, default_port = "http", 80
    elif scheme == "https":
        guarded_scheme, default_port = "https", 443
    else:
        return FetchCode.SCHEME_NOT_ALLOWED
    netloc = parts.netloc
    if "@" in netloc:
        return FetchCode.CREDENTIALS_IN_URL
    if "[" in netloc or "]" in netloc:
        return FetchCode.HOST_NOT_ALLOWED
    raw_host = netloc.rpartition(":")[0] if ":" in netloc else netloc
    if not raw_host:
        return FetchCode.INVALID_URL
    host = _normalize_host(raw_host)
    if isinstance(host, FetchCode):
        return host
    refusal = _host_refusal(host)
    if refusal is not None:
        return refusal
    try:
        port = parts.port
    except ValueError:
        return FetchCode.INVALID_URL
    if port is not None and port != default_port:
        return FetchCode.PORT_NOT_ALLOWED
    if _has_encoded_separator(parts.path):
        return FetchCode.INVALID_URL
    path = remove_dot_segments(parts.path or "/")
    path_and_query = f"{path}?{parts.query}" if parts.query else path
    return GuardedUrl(
        scheme=guarded_scheme, host=host, port=default_port, path_and_query=path_and_query
    )
