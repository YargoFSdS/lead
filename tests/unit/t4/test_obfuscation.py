"""R25 (D1-D4, decode_cfemail, D7): desofuscação local de e-mail."""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.services.contact_extraction.obfuscation as obf
from app.services.contact_extraction.obfuscation import (
    ZW_CHARS,
    MarkupHit,
    count_unrecoverable,
    decode_cfemail,
    entity_encoded_emails,
    find_cf_markup,
    find_obfuscated,
    strip_invisible,
)
from app.services.contact_extraction.text import parse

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


def cf(html: str) -> list[tuple[str, str | None]]:
    return [(h.code, h.decoded) for h in find_cf_markup(parse(html))]


def test_d5_valido() -> None:
    assert cf(f'<span data-cfemail="{VENDAS}">[x]</span>') == [("D5", "vendas@empresa.example")]


def test_d5_invalidos_e_nao_email() -> None:
    html = '<a data-cfemail="zz">1</a><b data-cfemail="20">2</b><i data-cfemail="204f49">3</i>'
    assert cf(html) == [("D5", None), ("D5", None), ("D5", "oi")]


def test_markup_hit_guarda_o_no() -> None:
    hit = find_cf_markup(parse(f'<p data-cfemail="{VENDAS}">x</p>'))[0]
    assert isinstance(hit, MarkupHit)
    assert hit.node.tag == "p"


def test_d6_com_fragmento() -> None:
    html = f'<a href="/cdn-cgi/l/email-protection#{COMPRAS}">c</a>'
    assert cf(html) == [("D6", "compras@empresa.example")]


def test_d6_fragmento_invalido() -> None:
    assert cf('<a href="/cdn-cgi/l/email-protection#zz">c</a>') == [("D6", None)]


@pytest.mark.parametrize("href", ["/cdn-cgi/l/email-protection", "/cdn-cgi/l/email-protection#"])
def test_d6_sem_fragmento_sem_descendente(href: str) -> None:
    assert cf(f'<a href="{href}">c</a>') == [("D6", None)]


def test_d6_sem_fragmento_com_descendente_d5() -> None:
    html = f'<a href="/cdn-cgi/l/email-protection"><span data-cfemail="{VENDAS}">x</span></a>'
    assert cf(html) == [("D5", "vendas@empresa.example")]


def test_d6_sem_fragmento_descendente_d5_oculto_nao_vale() -> None:
    html = (
        f'<a href="/cdn-cgi/l/email-protection"><span hidden data-cfemail="{VENDAS}">x</span></a>'
    )
    assert cf(html) == [("D6", None)]


def test_d6_e_d5_descendente_sao_duas_ocorrencias() -> None:
    html = (
        f'<a href="/cdn-cgi/l/email-protection#{VENDAS}"><span data-cfemail="{VENDAS}">x</span></a>'
    )
    assert cf(html) == [("D6", "vendas@empresa.example"), ("D5", "vendas@empresa.example")]


def test_link_comum_nao_e_d6() -> None:
    assert cf('<a href="/contato#abc">c</a><a>sem href</a>') == []


@pytest.mark.parametrize(
    "html",
    [
        f'<div hidden><span data-cfemail="{VENDAS}">x</span></div>',
        f'<p style="display:none"><a href="/cdn-cgi/l/email-protection#{VENDAS}">x</a></p>',
        f'<p aria-hidden="true"><b data-cfemail="{VENDAS}">x</b></p>',
        f'<script><a data-cfemail="{VENDAS}"></a></script>',
    ],
)
def test_cf_em_oculto_nao_conta(html: str) -> None:
    assert cf(html) == []


def test_n1_positivo_e_negativo() -> None:
    n1 = '<span style="unicode-bidi:bidi-override;direction:rtl">elpmaxe.aserpme@cas</span>'
    assert count_unrecoverable(parse(n1)) == 1
    sem_arroba = '<span style="unicode-bidi:bidi-override;direction:rtl">texto</span>'
    assert count_unrecoverable(parse(sem_arroba)) == 0
    so_rtl = '<span style="direction:rtl">a@b</span>'
    assert count_unrecoverable(parse(so_rtl)) == 0
    sem_style = "<span>a@b.com</span>"
    assert count_unrecoverable(parse(sem_style)) == 0
    sem_rtl = '<span style="unicode-bidi:embed;direction:ltr">a@b</span>'
    assert count_unrecoverable(parse(sem_rtl)) == 0


def test_n1_aninhado_conta_uma_vez() -> None:
    st = 'style="unicode-bidi:bidi-override;direction:rtl"'
    assert count_unrecoverable(parse(f"<div {st}><span {st}>a@b</span></div>")) == 1


def test_n1_texto_do_descendente_vale() -> None:
    st = 'style="unicode-bidi:bidi-override;direction:rtl"'
    assert count_unrecoverable(parse(f"<div {st}><b>a@b</b></div>")) == 1


def test_n2_positivo_e_negativo() -> None:
    js = "<a href=\"javascript:location='mai'+'lto:x'+'@'+'e.example'\">f</a>"
    assert count_unrecoverable(parse(js)) == 1
    assert count_unrecoverable(parse('<a href="JavaScript:void(0)">f</a>')) == 0
    assert count_unrecoverable(parse("<a href=\"javascript:go('mailto')\">f</a>")) == 1
    assert count_unrecoverable(parse('<a href="mailto:a@b.com">f</a>')) == 0
    assert count_unrecoverable(parse('<a href="/x" onclick="location=\'mailto:a\'">f</a>')) == 1
    assert count_unrecoverable(parse('<button onclick="x@y">f</button>')) == 1
    assert count_unrecoverable(parse('<button onclick="go()">f</button>')) == 0
    assert count_unrecoverable(parse('<div onclick="MAILTO">f</div>')) == 1


def test_n_em_oculto_nao_conta() -> None:
    html = (
        '<div hidden><a href="javascript:a@b">f</a>'
        '<span style="unicode-bidi:bidi-override;direction:rtl">a@b</span></div>'
    )
    assert count_unrecoverable(parse(html)) == 0


def test_fixture_protecoes_deteccao() -> None:
    tree = parse(Path("tests/fixtures/t4/ofuscacao/protecoes.html").read_text(encoding="utf-8"))
    assert [(h.code, h.decoded) for h in find_cf_markup(tree)] == [
        ("D5", "vendas@empresa.example"),
        ("D6", "compras@empresa.example"),
    ]
    assert count_unrecoverable(tree) == 2


def test_markup_em_arvore_profunda_e_linear() -> None:
    html = (
        "<div>" * 5000 + f'<a data-cfemail="{VENDAS}">x</a>' + 'x@y<b style="direction:rtl">' * 2000
    )
    from selectolax.lexbor import LexborHTMLParser

    t0 = time.perf_counter()
    tree = LexborHTMLParser(html)  # sem os tetos de R29: mede só os percursos
    find_cf_markup(tree)
    count_unrecoverable(tree)
    assert time.perf_counter() - t0 < 3.0


def test_ancoras_cloudflare_aninhadas_nao_refazem_a_descida() -> None:
    html = '<a href="/cdn-cgi/l/email-protection"><b>' * 1500 + "<i>x</i>" * 1500
    from selectolax.lexbor import LexborHTMLParser

    t0 = time.perf_counter()
    hits = find_cf_markup(LexborHTMLParser(html))  # sem os tetos de R29: mede só o percurso

    assert time.perf_counter() - t0 < 2.0
    assert len(hits) == 1500  # nenhuma tem data-cfemail visível dentro: todas são D6 sem código


def test_ancora_cloudflare_com_cfemail_visivel_dentro_nao_e_irrecuperavel() -> None:
    html = f'<a href="/cdn-cgi/l/email-protection"><span data-cfemail="{VENDAS}">x</span></a>'
    achados = find_cf_markup(parse(html))

    assert [(h.code, h.decoded) for h in achados] == [("D5", "vendas@empresa.example")]


def test_arvore_vazia() -> None:
    tree = parse("")
    assert find_cf_markup(tree) == []
    assert count_unrecoverable(tree) == 0


def test_padrao_sobreposto_nao_gera_segundo_candidato() -> None:
    achados = find_obfuscated("x [at] y.com at z dot org")
    assert [(m.code, m.candidate) for m in achados] == [("D1", "x@y.com")]


def test_entity_candidato_rejeitado_por_normalize() -> None:
    assert entity_encoded_emails("a&#64;b.123") == frozenset()


def test_arvore_sem_raiz() -> None:
    sem_raiz = SimpleNamespace(root=None)
    assert find_cf_markup(sem_raiz) == []  # type: ignore[arg-type]
    assert count_unrecoverable(sem_raiz) == 0  # type: ignore[arg-type]
