"""R7, R8: leitura limitada, descompressão limitada e decodificação."""

from __future__ import annotations

import asyncio
import gzip
import zlib
from collections.abc import AsyncIterator, Callable

import pytest

from app.providers.http.body import (
    READ_CHUNK_BYTES,
    decode_body,
    parse_mime,
    read_limited,
)
from app.providers.http.codes import FetchCode

LIMIT = 1_000


class Source:
    """Gerador assíncrono que conta os blocos pedidos."""

    def __init__(self, blocks: list[bytes]) -> None:
        self.blocks = blocks
        self.pulled = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for block in self.blocks:
            self.pulled += 1
            yield block


def chop(data: bytes, size: int) -> list[bytes]:
    return [data[i : i + size] for i in range(0, len(data), size)] or [b""]


def never() -> bool:
    return False


def read(
    blocks: list[bytes],
    *,
    encoding: str | None = None,
    limit: int = LIMIT,
    expired: Callable[[], bool] = never,
) -> tuple[bytes | FetchCode, Source]:
    src = Source(blocks)
    result = asyncio.run(
        read_limited(src.__aiter__(), content_encoding=encoding, max_bytes=limit, expired=expired)
    )
    return result, src


def test_exact_limit_accepted() -> None:
    result, _ = read(chop(b"a" * LIMIT, 300))
    assert result == b"a" * LIMIT


def test_limit_plus_one_rejected() -> None:
    result, _ = read(chop(b"a" * (LIMIT + 1), 300))
    assert result is FetchCode.RESPONSE_TOO_LARGE


def test_stops_at_block_that_overflows() -> None:
    result, src = read([b"a" * 600] * 5_000)
    assert result is FetchCode.RESPONSE_TOO_LARGE
    assert src.pulled == 2


def test_five_megabytes_consumes_at_most_limit_plus_one_block() -> None:
    blocks = chop(b"x" * 5_000_000, READ_CHUNK_BYTES)
    result, src = read(blocks, limit=1_000_000)
    assert result is FetchCode.RESPONSE_TOO_LARGE
    assert src.pulled <= 1_000_000 // READ_CHUNK_BYTES + 1


def test_empty_body() -> None:
    assert read([])[0] == b""
    assert read([b""], encoding="gzip")[0] == b""


def test_expired_on_third_block_is_timeout_and_stops() -> None:
    calls = 0

    def expired() -> bool:
        nonlocal calls
        calls += 1
        return calls == 3

    result, src = read([b"a"] * 10, expired=expired)
    assert result is FetchCode.TIMEOUT
    assert src.pulled == 3


@pytest.mark.parametrize("enc", [None, "identity", "IDENTITY", " identity "])
def test_identity_encodings(enc: str | None) -> None:
    assert read([b"abc"], encoding=enc)[0] == b"abc"


@pytest.mark.parametrize("enc", ["gzip", "x-gzip", "GZIP", " Gzip "])
def test_gzip_encodings(enc: str) -> None:
    assert read(chop(gzip.compress(b"ola"), 5), encoding=enc)[0] == b"ola"


def test_deflate_zlib_and_raw_not_required_but_zlib_accepted() -> None:
    assert read([zlib.compress(b"ola")], encoding="deflate")[0] == b"ola"


@pytest.mark.parametrize(
    "enc", ["br", "zstd", "gzip, br", "gzip, gzip", "gzip,", ",gzip", "compress", ""]
)
def test_other_encodings_not_allowed(enc: str) -> None:
    result, src = read([b"abc"], encoding=enc)
    assert result is FetchCode.ENCODING_NOT_ALLOWED
    assert src.pulled == 0


def test_gzip_exact_limit_accepted() -> None:
    data = b"a" * LIMIT
    assert read(chop(gzip.compress(data), 7), encoding="gzip")[0] == data


def test_gzip_bomb_rejected_without_materializing() -> None:
    bomb = gzip.compress(b"\0" * 50_000_000)
    assert len(bomb) < 100_000
    result, src = read([bomb], encoding="gzip", limit=1_000_000)
    assert result is FetchCode.RESPONSE_TOO_LARGE
    assert src.pulled == 1


def test_gzip_bomb_in_many_small_blocks() -> None:
    bomb = gzip.compress(b"\0" * 10_000_000)
    result, _ = read(chop(bomb, 100), encoding="gzip", limit=100_000)
    assert result is FetchCode.RESPONSE_TOO_LARGE


def test_gzip_limit_plus_one_rejected() -> None:
    result, _ = read([gzip.compress(b"a" * (LIMIT + 1))], encoding="gzip")
    assert result is FetchCode.RESPONSE_TOO_LARGE


def test_output_buffered_inside_zlib_is_drained() -> None:
    # Toda a entrada cabe num bloco, mas a saída excede o limite várias vezes.
    result, _ = read([gzip.compress(b"a" * 5_000)], encoding="gzip", limit=100)
    assert result is FetchCode.RESPONSE_TOO_LARGE


def test_corrupt_gzip_is_protocol_error() -> None:
    assert read([b"isto nao e gzip"], encoding="gzip")[0] is FetchCode.PROTOCOL_ERROR


def test_corrupt_gzip_middle_is_protocol_error() -> None:
    data = bytearray(gzip.compress(b"abc" * 500))
    data[len(data) // 2] ^= 0xFF
    data[-5] ^= 0xFF
    assert read([bytes(data)], encoding="gzip")[0] is FetchCode.PROTOCOL_ERROR


def test_truncated_gzip_is_protocol_error() -> None:
    truncated = gzip.compress(b"abc" * 100)[:-10]
    assert read([truncated], encoding="gzip")[0] is FetchCode.PROTOCOL_ERROR


def test_trailing_garbage_after_stream_is_ignored() -> None:
    blocks = [gzip.compress(b"ola"), b"lixo" * 100_000]
    assert read(blocks, encoding="gzip", limit=100)[0] == b"ola"


def test_second_member_is_not_decompressed() -> None:
    blocks = [gzip.compress(b"a"), gzip.compress(b"\0" * 10_000_000)]
    assert read(blocks, encoding="gzip", limit=100)[0] == b"a"


def test_expired_checked_in_compressed_path() -> None:
    result, _ = read(chop(gzip.compress(b"abc" * 500), 5), encoding="gzip", expired=lambda: True)
    assert result is FetchCode.TIMEOUT


def test_parse_mime() -> None:
    assert parse_mime("TEXT/HTML ; Charset=UTF-8") == "text/html"
    assert parse_mime(" application/xhtml+xml") == "application/xhtml+xml"
    assert parse_mime(None) is None
    assert parse_mime("") is None
    assert parse_mime(";charset=utf-8") is None


def test_decode_header_charset() -> None:
    raw = "açaí".encode("iso-8859-1")
    assert decode_body(raw, "text/html; charset=ISO-8859-1") == "açaí"
    assert decode_body(raw, 'text/html; charset="iso-8859-1"') == "açaí"


def test_decode_meta_charset() -> None:
    raw = '<meta charset="windows-1252"><p>ç€'.encode("windows-1252")
    assert decode_body(raw, "text/html").endswith("ç€")
    raw2 = b'<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">\xe7'
    assert decode_body(raw2, None).endswith("ç")


def test_meta_charset_beyond_2048_bytes_ignored() -> None:
    raw = b" " * 2_100 + b'<meta charset="iso-8859-1">\xe7'
    assert decode_body(raw, "text/html").endswith("\ufffd")


def test_header_charset_beats_meta() -> None:
    raw = b'<meta charset="iso-8859-1">\xc3\xa7'
    assert decode_body(raw, "text/html; charset=utf-8").endswith("ç")


def test_unknown_charset_falls_back_to_utf8() -> None:
    assert decode_body("ç".encode(), "text/html; charset=x-desconhecido") == "ç"
    assert decode_body("ç".encode(), "text/html; charset=\x00") == "ç"


@pytest.mark.parametrize("name", ["rot13", "zlib", "base64", "hex", "bz2", "uu"])
def test_non_text_codecs_fall_back_to_utf8(name: str) -> None:
    assert decode_body(b"ola", f"text/html; charset={name}") == "ola"


def test_invalid_bytes_replaced_never_raise() -> None:
    assert decode_body(b"a\xff\xfeb", "text/html") == "a\ufffd\ufffdb"
    assert decode_body(b"\xff" * 10, "text/html; charset=utf-16") != ""


def test_utf8_bom_removed() -> None:
    assert decode_body(b"\xef\xbb\xbfola", None) == "ola"


def test_content_type_without_charset_param_uses_meta() -> None:
    assert decode_body(b'<meta charset="iso-8859-1">\xe7', "text/html; boundary=x").endswith("ç")


def test_meta_utf16_is_treated_as_utf8() -> None:
    assert decode_body(b'<meta charset="utf-16">ola', None).endswith("ola")


# --- revisão de segurança: charset fechado, teto bruto e parada no fim do gzip ----------------


@pytest.mark.parametrize("charset", ["undefined", "idna", "punycode", "rot13", "unicode_escape"])
def test_charset_fora_da_lista_cai_em_utf8_sem_levantar(charset: str) -> None:
    corpo = "olá".encode()
    assert decode_body(corpo, f"text/html; charset={charset}") == "olá"
    assert decode_body(b'<meta charset="' + charset.encode() + b'">ola', None).endswith("ola")


def test_charset_permitido_continua_valendo() -> None:
    assert decode_body("olá".encode("iso-8859-1"), "text/html; charset=ISO-8859-1") == "olá"
    assert decode_body("olá".encode("cp1252"), "text/html; charset=windows-1252") == "olá"


def test_decode_de_punycode_grande_e_rapido() -> None:
    import time

    inicio = time.monotonic()
    decode_body(b"a-" + b"b" * 600_000, "text/html; charset=punycode")
    assert time.monotonic() - inicio < 1.0


def test_bytes_comprimidos_acima_do_teto_sao_recusados() -> None:
    result, _ = read([b"\x1f\x8b" + b"x" * (LIMIT + 200)], encoding="gzip")
    assert result is FetchCode.RESPONSE_TOO_LARGE


def test_leitura_para_no_fim_do_gzip() -> None:
    blocos = [gzip.compress(b"ola")] + [b"lixo" * 250] * 50
    result, src = read(blocos, encoding="gzip", limit=100_000)
    assert result == b"ola"
    assert src.pulled == 1


def test_gzip_incompressivel_de_exatamente_o_limite_e_aceito() -> None:
    import os

    data = os.urandom(LIMIT)
    packed = gzip.compress(data, compresslevel=0)
    assert len(packed) > LIMIT
    assert read(chop(packed, 100), encoding="gzip")[0] == data
