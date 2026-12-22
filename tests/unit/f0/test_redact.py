"""`redact_excerpt` (spec 00 §5.7, R17): trecho com o valor vira `[suprimido]` por inteiro."""

from __future__ import annotations

import time
from typing import Any

import pytest

from app.domain.enums import ContactType, SuppressionReason
from app.repositories.suppression import (
    REDACTED,
    _hit,
    add_suppression,
    redact_excerpt,
    value_patterns,
)
from tests.conftest import TEST_NOW

_EMAIL = "joao.silva@exemplo.com.br"
_PHONE = "+5511987654321"


@pytest.mark.parametrize(
    "excerpt",
    [
        "joao.silva@exemplo.com.br",
        "joao.silva [at] exemplo.com.br",
        "joao.silva(arroba)exemplo.com.br",
        "joao.silva&#64;exemplo.com.br",
        "mailto:joao.silva%40exemplo.com.br",
        "joao.silva @ exemplo.com.br",
        "joao.silva@EXEMPLO.com.br",
        "joao.silva\u200b@exemplo.com.br",
        "joao.silva\uff20exemplo.com.br",
        "joao.silva [at] exemplo [dot] com [dot] br",
        "joao.silva%2540exemplo.com.br",
        "joao.silva&amp;#64;exemplo.com.br",
        "joao.silva<at>exemplo.com.br",
        # B1: invisíveis (Cf, seletores de variação, CGJ) e `at`/`dot`/`arroba`/`ponto` por extenso
        "joao\u034f.silva@exemplo.com.br",
        "joao.silva\u180e@exemplo.com.br",
        "joao.silva\u2063@exemplo.com.br",
        "joao.silva\ufe0f@exemplo.com.br",
        "joao.silva at exemplo dot com dot br",
        "JOAO.SILVA AT EXEMPLO DOT COM DOT BR",
        "joao ponto silva arroba exemplo ponto com ponto br",
        "joao.silva (at) exemplo (dot) com.br",
        "joao.silva\u00a0@\u00a0exemplo.com.br",
        "joao.silva@exemplo\u3002com\u3002br",
    ],
)
def test_email_vira_trecho_inteiro_suprimido(excerpt: str) -> None:
    assert redact_excerpt(ContactType.EMAIL, _EMAIL, f"fale com {excerpt} hoje") == REDACTED


@pytest.mark.parametrize(
    "excerpt",
    [
        "(11) 98765-4321",
        "+55 11 98765 4321",
        "(011) 98765-4321",
        "0xx11 98765-4321",
        "(0 15 11) 98765-4321",
        "0055 11 98765-4321",
        "11 9 8765/4321",
        "98765-4321",
        "11-98765\u20134321",
        "tel:011987654321",
        "+55 (0) 11 98765-4321",
        "\uff11\uff11 \uff19\uff18\uff17\uff16\uff15-\uff14\uff13\uff12\uff11",
        "wa.me/5511987654321?text=oi",
        "11_98765_4321",
        "tel:%2B55%2011%2098765-4321",
        "\u0669\u0668\u0667\u0666\u0665-\u0664\u0663\u0662\u0661 (11)",
        "11 \u00a0 \u00a0 98765 \u00a0 \u00a0 4321",
    ],
)
def test_telefone_vira_trecho_inteiro_suprimido(excerpt: str) -> None:
    assert redact_excerpt(ContactType.PHONE, _PHONE, f"ligue {excerpt} agora") == REDACTED


def test_nunca_devolve_texto_decodificado() -> None:
    text = "&lt;script&gt;alert(1)&lt;/script&gt; joao.silva&#64;exemplo.com.br 100%25 off"
    assert redact_excerpt(ContactType.EMAIL, _EMAIL, text) == REDACTED
    assert (
        redact_excerpt(ContactType.EMAIL, _EMAIL, "x%00y joao.silva%40exemplo.com.br") == REDACTED
    )


def test_outro_valor_no_trecho_nao_e_tocado() -> None:
    text = "fale com vendas@x.example ou 21 3000-0000"
    assert redact_excerpt(ContactType.EMAIL, "contato@empresa.example", text) == text
    assert redact_excerpt(ContactType.PHONE, "+5521999998888", text) == text


def test_sem_ocorrencia_devolve_igual() -> None:
    assert redact_excerpt(ContactType.EMAIL, _EMAIL, "nada aqui &amp; 50%") == "nada aqui &amp; 50%"


@pytest.mark.parametrize(
    "text",
    [
        "fale com mariana@x.com",  # o valor é substring: detecção larga, o trecho inteiro é trocado
        "ana@x.com.br",
        "ana@x.company",
        "x.ana@x.com",
        "ana@x.com-br",
        "E-mailana@x.comTelefone",
    ],
)
def test_email_detecao_larga_troca_quando_o_valor_e_substring(text: str) -> None:
    # revisão final 4, N3: errar para mais é aceitável (o trecho inteiro é trocado); errar para
    # menos deixa o e-mail na base
    assert redact_excerpt(ContactType.EMAIL, "ana@x.com", text) == REDACTED


@pytest.mark.parametrize("text", ["fale com bia@x.com", "ana@y.com", "ana at x.org", "x.com"])
def test_email_outro_valor_continua_intacto(text: str) -> None:
    assert redact_excerpt(ContactType.EMAIL, "ana@x.com", text) == text


@pytest.mark.parametrize(
    "excerpt",
    [
        "E-mailjoao.silva@exemplo.com.br",
        "joao.silva@exemplo.com.brTelefone: 11",
        "_joao.silva@exemplo.com.br_",
        "Sr.joao.silva@exemplo.com.br",
        "Fale+joao.silva@exemplo.com.br",
        "joao.silva@exemplo.com.br2024",
        "<b>joao.silva</b>@exemplo.com.br",
        "joao.silva@<span>exemplo.com.br",
        "joao.silva<br/>@exemplo.com.br",
        "joao.silva    @    exemplo.com.br",
        "joao.silva\n@\nexemplo\n.\ncom.br",
        "joao.silva=40exemplo.com.br",
        "joao . silva@exemplo.com.br",
        "joao.silva@ exemplo .com .br",
        "joao.\x01silva@exemplo.com.br",
        "joao.silva\u3164@exemplo.com.br",
        "joao.silva\u2800@exemplo.com.br",
    ],
)
def test_email_n3_html_espacos_e_texto_colado(excerpt: str) -> None:
    assert redact_excerpt(ContactType.EMAIL, _EMAIL, excerpt) == REDACTED


@pytest.mark.parametrize(
    "text", ["escreva ana@x.com.", "ana@x.com, ok", "(ana@x.com)", "ana@x.com. Obrigado"]
)
def test_email_com_pontuacao_ao_redor_casa(text: str) -> None:
    assert redact_excerpt(ContactType.EMAIL, "ana@x.com", text) == REDACTED


@pytest.mark.parametrize(
    "text",
    [
        "CEP 01198-765 nº 4321",
        "pedido 98765 e 4321 22",
        "55 anos, 11 filiais, 98765 clientes, 4321 lojas",
    ],
)
def test_telefone_nao_casa_numeros_parecidos(text: str) -> None:
    assert redact_excerpt(ContactType.PHONE, _PHONE, text) == text


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("+551120241231", "Publicado em 2024-12-31. CNPJ 11.222.333/0001-81"),
        ("+551120241231", "Balanço 2024/12/31"),
        ("+551130001234", "R$ 3.000,12 (34 parcelas)"),
        (_PHONE, "pedido 98765-4321"),
        ("+5511912345678", "ISBN 978-0-91234-567-8"),
        (_PHONE, "ref 11---98765---4321"),
        (_PHONE, "ref 11 -- 98765 -- 4321"),
    ],
)
def test_n5_telefone_sem_ddd_nao_varre_evidencia_nao_ligada(value: str, text: str) -> None:
    assert redact_excerpt(ContactType.PHONE, value, text, local=False) == text


def test_n5_telefone_local_so_vale_para_evidencia_ligada() -> None:
    assert redact_excerpt(ContactType.PHONE, _PHONE, "pedido 98765-4321") == REDACTED
    assert redact_excerpt(ContactType.PHONE, _PHONE, "ligue 98765-4321", local=True) == REDACTED
    assert redact_excerpt(ContactType.PHONE, _PHONE, "ligue 98765-4321", local=False) != REDACTED


def test_n5_telefone_com_ddd_continua_pego_sem_o_padrao_local() -> None:
    for text in ("(11) 98765-4321", "+55 11 98765 4321", "11.9.8765.4321", "tel:011987654321"):
        assert redact_excerpt(ContactType.PHONE, _PHONE, text, local=False) == REDACTED


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (_PHONE, "(11) 98765 - 4321"),
        ("+551133334444", "(11) 3333 \u2013 4444"),
        (_PHONE, "11 - 98765-4321"),
        (_PHONE, "+55 ( 11 ) 98765-4321"),
        (_PHONE, "(11) 98765 / 4321"),
        (_PHONE, "(11) 9 . 8765 . 4321"),
        (_PHONE, "(11) 98765\u00b74321"),
        (_PHONE, "(11) 98765\u20224321"),
        (_PHONE, "(11) 98765*4321"),
    ],
)
def test_telefone_com_separador_espacado_e_redigido(value: str, text: str) -> None:
    assert redact_excerpt(ContactType.PHONE, value, text, local=False) == REDACTED


@pytest.mark.parametrize("fill", ["1 - ", "1 ", "1 . ", "1(", "1\u00b7 ", "1 | "])
def test_telefone_texto_adversarial_longo_termina_rapido(fill: str) -> None:
    text = (fill * (200_000 // len(fill)))[:200_000]
    patterns = value_patterns(ContactType.PHONE, _PHONE, local=False)
    t0 = time.perf_counter()
    _hit(patterns, text)
    assert time.perf_counter() - t0 < 0.5


def test_n4_url_gigante_de_espacos_codificados_termina_rapido() -> None:
    patterns = value_patterns(ContactType.EMAIL, _EMAIL)
    t0 = time.perf_counter()
    assert _hit(patterns, "https://s.example/?q=" + "%20" * 30000) is False
    assert time.perf_counter() - t0 < 0.1


def test_fold_instavel_falha_fechada() -> None:
    nested = "%" + "25" * 40 + "40"  # camadas de `%25` além do limite de decodificação
    assert redact_excerpt(ContactType.EMAIL, _EMAIL, f"x {nested} y") == REDACTED


@pytest.mark.parametrize(
    ("contact_type", "value", "text"),
    [
        (ContactType.EMAIL, "ana.silva@exemplo.com.br", " . " * 100),
        (ContactType.EMAIL, "ana.silva@exemplo.com.br", " at " * 75),
        (ContactType.EMAIL, "a.b.c.d.e.f@g.h.i.com", " " * 300),
        (ContactType.EMAIL, "a.b.c.d.e.f@g.h.i.com", "a . b . c . d . e . f " * 14),
        (ContactType.PHONE, _PHONE, "1 " * 150),
        (ContactType.PHONE, _PHONE, "1--- " * 60),
        (ContactType.PHONE, _PHONE, "0 " * 150),
    ],
)
def test_trecho_adversarial_termina_rapido(
    contact_type: ContactType, value: str, text: str
) -> None:
    t0 = time.perf_counter()
    redact_excerpt(contact_type, value, text[:300])
    assert time.perf_counter() - t0 < 0.5


@pytest.mark.parametrize(
    ("contact_type", "value"),
    [
        (ContactType.EMAIL, "." * 30 + "@x.com"),
        (ContactType.EMAIL, "Ana@X.com"),
        (ContactType.EMAIL, " ana@x.com"),
        (ContactType.EMAIL, ""),
        (ContactType.EMAIL, "@" * 40),
        (ContactType.PHONE, "11987654321"),
        (ContactType.PHONE, "+5511"),
        (ContactType.PHONE, "+5"),
        (ContactType.PHONE, "ramal"),
        (ContactType.PHONE, ""),
    ],
)
async def test_add_suppression_recusa_valor_degenerado(
    contact_type: ContactType, value: str
) -> None:
    session: Any = None  # a validação vem antes de qualquer SQL
    with pytest.raises(ValueError, match="valor de supressão inválido") as exc:
        await add_suppression(
            session,
            contact_type=contact_type,
            normalized_value=value,
            reason=SuppressionReason.OPPOSITION,
            pepper=b"p",
            now=TEST_NOW,
        )
    assert value.strip() == "" or value not in str(exc.value)
