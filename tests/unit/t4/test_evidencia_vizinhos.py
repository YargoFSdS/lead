"""R27: o trecho e o rótulo nunca carregam dado de contato vizinho (terceira rodada)."""

from __future__ import annotations

from datetime import UTC, datetime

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
