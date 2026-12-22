"""R25 (D1-D4, decode_cfemail, D7): desofuscação local de e-mail."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

import app.services.contact_extraction.obfuscation as obf
from app.services.contact_extraction.obfuscation import (
    ZW_CHARS,
    decode_cfemail,
    entity_encoded_emails,
    find_obfuscated,
    strip_invisible,
)

VENDAS = "2056454e44415360454d50524553410e4558414d504c45"
COMPRAS = "20434f4d5052415360454d50524553410e4558414d504c45"


def cf_encode(email: str, key: int) -> str:
    return f"{key:02x}" + "".join(f"{b ^ key:02x}" for b in email.encode())


def test_cfemail_vetores_fixos() -> None:
    assert decode_cfemail(VENDAS) == "vendas@empresa.example"
    assert decode_cfemail(COMPRAS) == "compras@empresa.example"
    assert decode_cfemail("204f49") == "oi"


@pytest.mark.parametrize(
    "raw", ["", "20", "zz", "2056 45", "205", "ab" * 257, "00ff", "2056454e\n", "20" * 2 + "é"]
)
def test_cfemail_invalido_devolve_none(raw: str) -> None:
    assert decode_cfemail(raw) is None


def test_cfemail_limite_512_aceito() -> None:
    assert decode_cfemail("20" + "41" * 254 + "61") is not None  # 512 caracteres


@pytest.mark.parametrize("key", [0x00, 0x20, 0x7F, 0xFF])
@pytest.mark.parametrize("email", ["rh@empresa.example", "sac@empresa.example"])
def test_cfemail_ida_e_volta(email: str, key: int) -> None:
    assert decode_cfemail(cf_encode(email, key)) == email


def candidates(text: str) -> list[tuple[str, str]]:
    return [(m.code, m.candidate) for m in find_obfuscated(text)]


@pytest.mark.parametrize(
    "text",
    [
        "vendas [at] empresa [dot] example",
        "vendas (arroba) empresa (ponto) example",
        "vendas{at}empresa.example",
        "Vendas [AT] empresa [DOT] example",
    ],
)
def test_d1(text: str) -> None:
    assert candidates(text) == [("D1", "vendas@empresa.example")]


@pytest.mark.parametrize(
    "text", ["vendas AT empresa DOT example", "vendas arroba empresa ponto example"]
)
def test_d2(text: str) -> None:
    assert candidates(text) == [("D2", "vendas@empresa.example")]


def test_d2_varios_rotulos() -> None:
    assert candidates("vendas arroba empresa ponto com ponto br") == [
        ("D2", "vendas@empresa.com.br")
    ]


def test_d3() -> None:
    assert candidates("vendas @ empresa . example") == [("D3", "vendas@empresa.example")]


@pytest.mark.parametrize("zw", list(ZW_CHARS))
@pytest.mark.parametrize("lado", ["antes", "depois"])
def test_d4(zw: str, lado: str) -> None:
    text = f"vendas{zw}@empresa.example" if lado == "antes" else f"vendas@{zw}empresa.example"
    assert candidates(text) == [("D4", "vendas@empresa.example")]


@pytest.mark.parametrize(
    "text",
    [
        "Encontre-nos at the fair",
        "vendas At empresa Dot example",
        "preço @ R$ 10",
        "oferta @ 3 . 50",
        "vendas [at] empresa",
        "vendas [at] empresa [dot] 123",
        "vendas@empresa.example",
        "",
    ],
)
def test_nao_casa(text: str) -> None:
    assert find_obfuscated(text) == []


def test_posicoes_cobrem_o_trecho_publicado() -> None:
    text = "Fale: vendas [at] empresa [dot] example agora"
    (m,) = find_obfuscated(text)
    assert text[m.start : m.end] == "vendas [at] empresa [dot] example"


def test_trecho_casado_nao_e_reexaminado() -> None:
    text = "vendas [at] empresa [dot] example e compras AT loja DOT example"
    assert candidates(text) == [
        ("D1", "vendas@empresa.example"),
        ("D2", "compras@loja.example"),
    ]
    spans = [(m.start, m.end) for m in find_obfuscated(text)]
    assert spans == sorted(spans)


def test_find_obfuscated_nao_filtra_r22() -> None:
    assert candidates("noreply [at] empresa [dot] example") == [("D1", "noreply@empresa.example")]


def test_strip_invisible() -> None:
    assert strip_invisible("a\u200bb\u200c\u200d\u2060\ufeff\u00adc") == "abc"
    assert strip_invisible("abc") == "abc"


@pytest.mark.parametrize(
    "html",
    [
        "vendas&#64;empresa.example",
        "vendas&#x40;empresa&#46;example",
        "vendas&commat;empresa&period;example",
        "&#118;endas@empresa.example",
    ],
)
def test_entity_encoded(html: str) -> None:
    assert entity_encoded_emails(html) == frozenset({"vendas@empresa.example"})


@pytest.mark.parametrize(
    "html", ["vendas@empresa.example", "Tom &amp; Jerry", "[email&#160;protected]", ""]
)
def test_entity_encoded_vazio(html: str) -> None:
    assert entity_encoded_emails(html) == frozenset()


def test_entity_em_html_real() -> None:
    html = '<p>Fale: <a href="mailto:x@y.example">vendas&#64;empresa.example</a></p>'
    assert entity_encoded_emails(html) == frozenset({"vendas@empresa.example"})


@pytest.mark.parametrize(
    "hostil",
    [
        "a" * 200_000,
        "a [at] " * 30_000,
        "a." * 100_000,
        "a [at] b" + "." * 100_000,
        "x [at] " + "a.a" * 50_000,
        "a" + "\u200b" * 200_000,
        "a" + " " * 200_000 + "b",
        "a @ " + "b . " * 50_000,
        "a arroba " + "b ponto " * 30_000,
        "a@" + "b-" * 100_000,
        "&#64;" * 50_000,
        "a&#64;" + "b" * 100_000,
        "a@" * 100_000 + "&",
    ],
)
def test_entradas_hostis_em_tempo_linear(hostil: str) -> None:
    t0 = time.perf_counter()
    find_obfuscated(hostil)
    entity_encoded_emails(hostil)
    assert time.perf_counter() - t0 < 2.0


def test_modulo_sem_rede() -> None:
    source = Path(obf.__file__).read_text(encoding="utf-8")
    for proibido in ("httpx", "socket", "urllib", "aiohttp", "requests"):
        assert f"import {proibido}" not in source
        assert f"from {proibido}" not in source


def test_fixture_protecoes_tem_vetores() -> None:
    html = Path("tests/fixtures/t4/ofuscacao/protecoes.html").read_text(encoding="utf-8")
    assert VENDAS in html
    assert COMPRAS in html
