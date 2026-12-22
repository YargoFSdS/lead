"""R7-R8: leitura limitada, descompressão limitada e decode do corpo."""

from __future__ import annotations

import codecs
import re
import zlib
from collections.abc import AsyncIterator, Callable
from typing import Final

from app.providers.http.codes import FetchCode

HTML_MIME_TYPES: Final = frozenset({"text/html", "application/xhtml+xml"})
READ_CHUNK_BYTES: Final = 65_536

_META_SNIFF_BYTES: Final = 2_048
_ZLIB_ENCODINGS: Final = frozenset({"gzip", "x-gzip", "deflate"})
_IDENTITY: Final = frozenset({"identity"})
_CHARSET_PARAM_RE: Final = re.compile(
    r"""charset\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s;"']+))""", re.IGNORECASE
)
_META_CHARSET_RE: Final = re.compile(
    rb"""<meta[^>]{0,512}?charset\s*=\s*["']?\s*([A-Za-z0-9_:.\-]{1,64})""", re.IGNORECASE
)


def parse_mime(content_type: str | None) -> str | None:
    if content_type is None:
        return None
    mime = content_type.split(";", 1)[0].strip().lower()
    return mime or None


# Lista fechada (R7): o charset vem do site e codecs como punycode (quadrático), idna e
# undefined (levantam UnicodeError) não podem ser escolhidos por ele.
_ALLOWED_CHARSETS: Final = (
    "utf-8",
    "us-ascii",
    *(f"iso-8859-{n}" for n in range(1, 17) if n != 12),
    *(f"windows-{n}" for n in range(1250, 1259)),
    "shift_jis",
    "euc-jp",
    "iso-2022-jp",
    "gb18030",
    "gbk",
    "big5",
    "euc-kr",
)


def _canonical_allowed() -> frozenset[str]:
    names: set[str] = set()
    for name in _ALLOWED_CHARSETS:
        try:
            names.add(codecs.lookup(name).name)
        except LookupError:  # pragma: no cover - codec ausente nesta build
            continue
    return frozenset(names)


_ALLOWED_CODECS: Final = _canonical_allowed()


def _known_text_codec(name: str) -> str | None:
    """Nome canônico do codec só se estiver na lista fechada; senão None (cai em UTF-8)."""
    try:
        info = codecs.lookup(name.strip())
    except (LookupError, ValueError):
        return None
    return info.name if info.name in _ALLOWED_CODECS else None


def _header_charset(content_type: str | None) -> str | None:
    if not content_type or ";" not in content_type:
        return None
    match = _CHARSET_PARAM_RE.search(content_type.split(";", 1)[1])
    if match is None:
        return None
    return _known_text_codec(match.group(1) or match.group(2) or match.group(3) or "")


def _meta_charset(data: bytes) -> str | None:
    match = _META_CHARSET_RE.search(data[:_META_SNIFF_BYTES])
    if match is None:
        return None
    name = _known_text_codec(match.group(1).decode("ascii", "replace"))
    # UTF-16/32 declarados em <meta> não são plausíveis num corpo ASCII-compatível.
    if name is not None and name.startswith(("utf-16", "utf-32")):
        return "utf-8"
    return name


def decode_body(data: bytes, content_type: str | None) -> str:
    charset = _header_charset(content_type) or _meta_charset(data) or "utf-8"
    if charset == "utf-8":
        charset = "utf-8-sig"
    try:
        return data.decode(charset, errors="replace")
    except (LookupError, UnicodeError):
        return data.decode("utf-8-sig", errors="replace")


async def read_limited(
    chunks: AsyncIterator[bytes],
    *,
    content_encoding: str | None,
    max_bytes: int,
    expired: Callable[[], bool],
) -> bytes | FetchCode:
    encoding = (content_encoding or "").strip().lower()
    if content_encoding is None or encoding in _IDENTITY:
        decomp = None
    elif encoding in _ZLIB_ENCODINGS:
        decomp = zlib.decompressobj(wbits=47)
    else:
        return FetchCode.ENCODING_NOT_ALLOWED

    out = bytearray()
    received_any = False
    raw_total = 0
    async for chunk in chunks:
        received_any = received_any or bool(chunk)
        raw_total += len(chunk)
        if raw_total > max_bytes:  # R8: o teto vale também para os bytes brutos
            return FetchCode.RESPONSE_TOO_LARGE
        if decomp is None:
            out += chunk
            if len(out) > max_bytes:
                return FetchCode.RESPONSE_TOO_LARGE
        else:
            failure = _inflate(decomp, chunk, out, max_bytes)
            if failure is not None:
                return failure
        if expired():
            return FetchCode.TIMEOUT
        if decomp is not None and decomp.eof:
            break  # depois do fim do fluxo, o resto nem é lido
    if decomp is not None and received_any and not decomp.eof:
        return FetchCode.PROTOCOL_ERROR
    return bytes(out)


def _inflate(
    decomp: zlib._Decompress, chunk: bytes, out: bytearray, max_bytes: int
) -> FetchCode | None:
    data = chunk
    while True:
        room = max_bytes - len(out) + 1  # um byte além do limite basta para detectar
        try:
            piece = decomp.decompress(data, room)
        except zlib.error:
            return FetchCode.PROTOCOL_ERROR
        out += piece
        if len(out) > max_bytes:
            return FetchCode.RESPONSE_TOO_LARGE
        data = decomp.unconsumed_tail
        if decomp.eof or (len(piece) < room and not data):
            return None
