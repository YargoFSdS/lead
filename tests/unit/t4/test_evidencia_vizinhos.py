"""R27: o trecho e o rótulo nunca carregam dado de contato vizinho (terceira rodada)."""

from __future__ import annotations

import time
import unicodedata
from datetime import UTC, datetime
from html import escape

import pytest

from app.domain.enums import ContactType, PageKind
from app.services.contact_extraction import ExtractionResult, extract_contacts

CAPTURED = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
PROPRIO = "rh@empresa.com.br"


def _extrai(html: str) -> ExtractionResult:
    return extract_contacts(
        html,
        page_url="https://empresa.com.br/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.com.br",
        captured_at=CAPTURED,
    )


def _evidencia(html: str, valor: str) -> str:
    """Rótulo e trecho do contato `valor`, juntos."""
    achados = [c for c in _extrai(html).contacts if c.contact.normalized_value == valor]
    assert len(achados) == 1, [c.contact.normalized_value for c in _extrai(html).contacts]
    return f"{achados[0].contact.context}|{achados[0].excerpt}"


VIZINHOS = {
    "acento-no-vizinho": (
        f"<p>Fale com joão.silva@gmail.com ou {PROPRIO} hoje</p>",
        ("silva", "gmail"),
    ),
    "unicode-colado": (f"<p>maria.rh@gmail.comé e {PROPRIO}</p>", ("maria", "gmail")),
    "ancora-mailto": (
        f'<p><a href="mailto:{PROPRIO}">joão.silva@gmail.com</a></p>',
        ("silva", "gmail"),
    ),
    "arroba-largo": (f"<p>ana.souza＠gmail.com {PROPRIO}</p>", ("souza", "gmail")),
    "arroba-colchetes": (f"<p>ana.souza[@]gmail.com {PROPRIO}</p>", ("souza", "gmail")),
    "arroba-com-espaco": (f"<p>ana.souza @gmail.com {PROPRIO}</p>", ("souza", "gmail")),
    "at-entre-colchetes": (f"<p>ana.souza[ at ]gmail.com {PROPRIO}</p>", ("souza", "gmail")),
    "telefone-estrangeiro": (f"<p>Ana +351 912 345 678 ou {PROPRIO}</p>", ("912", "345")),
    "telefone-espacado": (f"<p>Ana 9 8765 4321 ou {PROPRIO}</p>", ("8765", "4321")),
    "cpf-espacado": (f"<p>CPF 123 456 789 09 Ana {PROPRIO}</p>", ("456", "789")),
}


@pytest.mark.parametrize("nome", VIZINHOS)
def test_vizinho_nao_vaza_e_o_valor_proprio_continua_visivel(nome: str) -> None:
    html, proibidos = VIZINHOS[nome]

    texto = _evidencia(html, PROPRIO)

    assert PROPRIO in texto
    for trecho in proibidos:
        assert trecho not in texto


def test_corte_de_vizinho_que_toca_o_telefone_proprio_so_perde_a_parte_de_fora() -> None:
    html = "<body><p>Maria: maria.silva@gmail.com.11 98765-4321</p>"

    telefones = [c for c in _extrai(html).contacts if c.contact.type is ContactType.PHONE]

    assert len(telefones) == 1
    texto = f"{telefones[0].contact.context}|{telefones[0].excerpt}"
    assert "maria.silva" not in texto
    assert "98765-4321" in texto


def test_pontuacao_colada_ao_valor_proprio_nao_vira_redacao() -> None:
    texto = _evidencia(f"<p>Contato: ({PROPRIO}), obrigado</p>", PROPRIO)

    assert "[…]" not in texto


# --- quarta rodada: separadores Unicode, arroba pequeno e "token at token.tld" ----------------

VIZINHOS_4 = {
    "tel-en-dash": (f"<p>Ana Souza 98888\u20137777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-hifen-nao-quebra": (f"<p>Ana (11) 98888\u20117777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-menos": (f"<p>Ana 11 98888\u22127777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-hifen-largo": (f"<p>Ana 98888\uff0d7777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-travessao": (f"<p>Ana Whats: 98888\u20147777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-barra": (f"<p>Ana 11/98888/7777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-sublinhado": (f"<p>Ana 11_98888_7777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-ponto-medio": (f"<p>Ana 98888\u00b77777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-asterisco": (f"<p>Ana 98888*7777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-dois-pontos": (f"<p>Ana 98888:7777 {PROPRIO}</p>", ("98888", "7777")),
    "tel-virgula": (f"<p>Ana 9.8888,7777 {PROPRIO}</p>", ("8888", "7777")),
    "cpf-hifen-unicode": (f"<p>CPF 123\u2010456\u2010789\u201009 {PROPRIO}</p>", ("456", "789")),
    "cpf-barra": (f"<p>CPF 123/456/789/09 {PROPRIO}</p>", ("456", "789")),
    "arroba-pequeno": (f"<p>ana.souza\ufe6bgmail.com {PROPRIO}</p>", ("souza", "gmail")),
    "arroba-palavra": (f"<p>ana.souza arroba gmail.com {PROPRIO}</p>", ("souza", "gmail")),
    "at-palavra-maiusculo": (f"<p>ana.souza AT gmail.com {PROPRIO}</p>", ("souza", "gmail")),
    "at-entre-parenteses": (f"<p>ana.souza (at) gmail.com {PROPRIO}</p>", ("souza", "gmail")),
}


@pytest.mark.parametrize("nome", VIZINHOS_4)
def test_separadores_unicode_e_arrobas_alternativos_nao_vazam(nome: str) -> None:
    html, proibidos = VIZINHOS_4[nome]
    evidencia = _evidencia(f"<body>{html}", PROPRIO)

    for pedaco in proibidos:
        assert pedaco not in evidencia


def test_rotulo_json_ld_nao_vaza_telefone_com_separador_unicode() -> None:
    html = (
        '<script type="application/ld+json">{"@type":"Organization","email":"rh@empresa.com.br",'
        '"contactPoint":{"@type":"ContactPoint",'
        '"contactType":"ana.souza arroba gmail.com 98888\u20137777","telephone":"+551133334444"}}'
        "</script>"
    )
    achados = [c for c in _extrai(html).contacts if c.contact.type is ContactType.PHONE]

    assert achados
    for c in achados:
        assert "98888" not in c.excerpt
        assert "souza" not in c.excerpt


# --- quarta rodada (M1): invisíveis, separadores e arroba por extenso -------------------------

INVISIVEIS = ["\u200e", "\u200f", "\u061c", "\u034f", "\u180e", "\ufe0f", "\U000e0020", "\u2800"]
SEPARADORES = [*list("~|=\\'\"•・﹣⁃⁻#%!?^→°§"), "][", "{-}"]
ARROBAS_COM_ESPACO = [
    "(a)",
    "[a]",
    "-at-",
    "*at*",
    "_at_",
    "'at'",
    "/at/",
    "«at»",
    "at:",
    "arroba,",
    "-arroba-",
    "at",
    "ARROBA",
]


def _sem_vazar(html: str, proibidos: tuple[str, ...]) -> None:
    texto = _evidencia(html, PROPRIO)
    assert PROPRIO in texto
    for trecho in proibidos:
        assert trecho not in texto, texto


@pytest.mark.parametrize("invisivel", INVISIVEIS, ids=lambda c: f"U+{ord(c):04X}")
@pytest.mark.parametrize("com_hifen", [False, True], ids=["colado", "com-hifen"])
def test_invisivel_no_meio_do_telefone_vizinho_nao_esconde_o_vazamento(
    invisivel: str, com_hifen: bool
) -> None:
    meio = f"{invisivel}-" if com_hifen else invisivel
    _sem_vazar(f"<body><p>Ana 98888{meio}7777 / {PROPRIO}</p>", ("98888", "7777"))


@pytest.mark.parametrize("separador", SEPARADORES)
def test_separador_exotico_no_telefone_vizinho_e_redigido(separador: str) -> None:
    if separador == "][":
        numero = "[98888][7777]"
    elif separador == "{-}":
        numero = "98888{-}7777"
    else:
        numero = f"98888{separador}7777"
    html = f"<body><p>Ana {escape(numero, quote=False)} / {PROPRIO}</p>"
    _sem_vazar(html, ("98888", "7777"))


@pytest.mark.parametrize("arroba", ARROBAS_COM_ESPACO)
def test_arroba_por_extenso_com_enfeite_no_email_vizinho_e_redigida(arroba: str) -> None:
    _sem_vazar(
        f"<body><p>Ana ana.souza {escape(arroba, quote=False)} gmail.com / {PROPRIO}</p>",
        ("gmail", "souza"),
    )


@pytest.mark.parametrize("arroba", ["(a)", "[a]"])
def test_arroba_entre_colchetes_colada_no_email_vizinho_e_redigida(arroba: str) -> None:
    _sem_vazar(
        f"<body><p>Ana ana.souza{arroba}gmail.com / {PROPRIO}</p>",
        ("gmail", "souza"),
    )


def test_arroba_com_dominio_separado_por_pontos_soltos_e_redigida() -> None:
    _sem_vazar(
        f"<body><p>Ana ana.souza arroba gmail . com / {PROPRIO}</p>",
        ("gmail", "souza"),
    )


def test_a_isolado_antes_do_proprio_email_nao_vira_redacao() -> None:
    texto = _evidencia(f"<body><p>Escreva a {PROPRIO} hoje</p>", PROPRIO)

    assert "[…]" not in texto
    assert "Escreva a" in texto


def test_ancora_gigante_com_o_proprio_email_repetido_termina_rapido() -> None:
    """M4: custo da redação da âncora é limitado (corte + busca binária)."""
    ancora = "rh@empresa.com.br " * (2_000_000 // 18)
    html = f'<body><p><a href="mailto:{PROPRIO}">{ancora}</a></p>'

    inicio = time.perf_counter()
    achados = [c for c in _extrai(html).contacts if c.contact.normalized_value == PROPRIO]

    # ~1 s em linha, ~2,6 s sob cobertura; a versão quadrática levava minutos
    assert time.perf_counter() - inicio < 5.0
    assert len(achados) == 1
    assert len(achados[0].excerpt) <= 160


def test_toda_a_categoria_cf_e_removida_do_texto() -> None:
    """M1: não é uma lista de caracteres; é a categoria Unicode inteira mais os extras."""
    from app.services.contact_extraction.evidence import _clean

    cf = [cp for cp in range(0x110000) if unicodedata.category(chr(cp)) == "Cf"]
    assert cf
    for cp in cf:
        assert _clean(f"a{chr(cp)}b") == "ab", hex(cp)
    for cp in (0x034F, 0x2800, *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0)):
        assert _clean(f"a{chr(cp)}b") == "ab", hex(cp)
    assert _clean("a  b\n c") == "a b c"
