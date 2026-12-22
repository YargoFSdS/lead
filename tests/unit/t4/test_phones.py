"""Testes unitários de telefone (spec 04 R23, §8 `test_phones.py`)."""

from __future__ import annotations

import pytest

from app.services.contact_extraction.phones import find_phones, mask_non_phones, parse_tel

NAO_TELEFONE = (
    "CNPJ 11.222.333/0001-81 - CEP 24020-005 - Fundada em 12/03/1998 - "
    "Pedido 2024000123 - R$ 3.555,01"
)


@pytest.mark.parametrize(
    ("texto", "e164"),
    [
        ("(21) 3555-0100", "+552135550100"),
        ("21 3555 0100", "+552135550100"),
        ("+55 21 3555-0199", "+552135550199"),
        ("(11) 98888-0101", "+5511988880101"),
        ("0800 701 0000", "+558007010000"),
    ],
)
def test_formato_publicado_vira_e164(texto: str, e164: str) -> None:
    achados = find_phones(f"Central: {texto}")

    assert [(e, raw) for e, raw, _, _ in achados] == [(e164, texto)]


def test_offsets_apontam_para_o_texto_original_mesmo_com_cnpj_antes() -> None:
    texto = "CNPJ 11.222.333/0001-81 Central (21) 3555-0100 fim"

    achados = find_phones(texto)

    assert len(achados) == 1
    e164, raw, inicio, fim = achados[0]
    assert e164 == "+552135550100"
    assert texto[inicio:fim] == raw == "(21) 3555-0100"


def test_numeros_que_nao_sao_telefone_nao_viram_contato() -> None:
    assert find_phones(NAO_TELEFONE) == []


def test_mask_non_phones_preserva_o_comprimento() -> None:
    mascarado = mask_non_phones(NAO_TELEFONE)

    assert len(mascarado) == len(NAO_TELEFONE)
    assert "11.222.333/0001-81" not in mascarado
    assert "24020-005" not in mascarado
    assert "12/03/1998" not in mascarado
    assert "R$ 3.555,01" not in mascarado


def test_mask_non_phones_nao_mexe_em_telefone() -> None:
    texto = "Central (21) 3555-0100"

    assert mask_non_phones(texto) == texto


def test_tel_com_extensao_ignora_o_que_vem_depois_do_ponto_e_virgula() -> None:
    assert parse_tel("tel:+55-21-3555-0100;ext=12") == "+552135550100"


def test_tel_com_mais_codificado_em_percent_xx() -> None:
    assert parse_tel("tel:%2B552135550100") == "+552135550100"


@pytest.mark.parametrize("href", ["tel:", "tel:;ext=12", "TEL:+55"])
def test_tel_sem_numero_utilizavel_devolve_none(href: str) -> None:
    assert parse_tel(href) is None


def test_numero_estrangeiro_e_descartado_no_texto() -> None:
    assert find_phones("Ligue +1 212 555 0100 agora") == []


def test_numero_estrangeiro_e_descartado_no_tel() -> None:
    assert parse_tel("tel:+1 212 555 0100") is None


@pytest.mark.parametrize(
    "href",
    [
        "https://wa.me/5511988880101",
        "https://api.whatsapp.com/send?phone=5511988880101",
        "https://web.whatsapp.com/send?phone=5511988880101",
        "https://t.me/empresa",
        "sms:+5511988880101",
        "callto:+5511988880101",
    ],
)
def test_link_de_mensagem_nao_e_fonte_de_telefone(href: str) -> None:
    assert parse_tel(href) is None
