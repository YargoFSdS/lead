"""R21, R22: mailto, candidatos em texto, normalização e lixo de e-mail."""

from __future__ import annotations

import pytest

from app.services.contact_extraction.emails import (
    EMAIL_RE,
    EmailVerdict,
    clean_email,
    find_emails,
    parse_mailto,
)

OK = EmailVerdict.OK
JUNK = EmailVerdict.JUNK
TECHNICAL = EmailVerdict.TECHNICAL


def _verdicts(text: str) -> list[EmailVerdict]:
    return [clean_email(candidate)[1] for candidate, _, _ in find_emails(text)]


def test_regex_literal_da_spec() -> None:
    expected = (
        r"(?<![\w.%+-])[A-Za-z0-9._%+-]{1,64}+@"
        r"[A-Za-z0-9-]++(?:\.[A-Za-z0-9-]++)++(?![\w-])"
    )
    assert EMAIL_RE.pattern == expected


@pytest.mark.parametrize(
    "texto",
    [
        "vendas@acme.com.br_setor",
        "maria@gmail.com.br\u00b2",
        "contato@mail.acme.c\u043em.br",  # o cirílico
        "vendas@acme.com.brÁrea do cliente",
        "contato@empresa.com.br\u00e9",
    ],
)
def test_dominio_nao_e_recortado_por_backtracking(texto: str) -> None:
    assert find_emails(texto) == []


@pytest.mark.parametrize(
    "texto",
    [
        "contato@empresa.com.br.",
        "Email: contato@empresa.com.br, tel",
        "(contato@empresa.com.br)",
        "contato@empresa.com.br\n",
    ],
)
def test_pontuacao_de_frase_depois_do_dominio_continua_valida(texto: str) -> None:
    assert [e[0] for e in find_emails(texto)] == ["contato@empresa.com.br"]


# --- mailto: -------------------------------------------------------------


def test_mailto_com_parametros_maiusculas_e_varios_destinatarios() -> None:
    href = (
        "mailto:Financeiro@Empresa.Example,%20compras@empresa.example"
        "?subject=Ol%C3%A1&cc=fiscal@empresa.example"
    )
    assert parse_mailto(href) == ["Financeiro@Empresa.Example", " compras@empresa.example"]


def test_mailto_cru_e_normalizado_por_clean_email() -> None:
    assert clean_email("Financeiro@Empresa.Example") == ("financeiro@empresa.example", OK)
    assert clean_email(" compras@empresa.example") == ("compras@empresa.example", OK)


def test_mailto_com_percent_40() -> None:
    assert parse_mailto("mailto:contato%40empresa.example") == ["contato@empresa.example"]


def test_mailto_com_espacos_iniciais_e_prefixo_em_maiusculas() -> None:
    assert parse_mailto("   MAILTO:contato@empresa.example") == ["contato@empresa.example"]


def test_mailto_com_parametro_depois_do_endereco() -> None:
    href = "mailto:contato@empresa.example?cc=x@y.example"
    assert parse_mailto(href) == ["contato@empresa.example"]


def test_mailto_separa_por_ponto_e_virgula_e_descarta_vazios() -> None:
    assert parse_mailto("mailto:a@empresa.example;b@empresa.example") == [
        "a@empresa.example",
        "b@empresa.example",
    ]
    assert parse_mailto("mailto:a@empresa.example,,b@empresa.example") == [
        "a@empresa.example",
        "b@empresa.example",
    ]


@pytest.mark.parametrize("href", ["mailto:", "mailto:?subject=Oi", "mailto:?cc=x@y.example"])
def test_mailto_vazio_ou_so_parametros_nao_rende_nada(href: str) -> None:
    assert parse_mailto(href) == []


def test_href_que_nao_e_mailto_nao_rende_nada() -> None:
    assert parse_mailto("https://empresa.example/contato") == []


# --- candidatos em texto -------------------------------------------------


def test_email_colado_em_pontuacao() -> None:
    text = "(contato@empresa.example)."
    found = find_emails(text)
    assert [candidate for candidate, _, _ in found] == ["contato@empresa.example"]
    candidate, start, end = found[0]
    assert text[start:end] == candidate


def test_dois_emails_no_mesmo_paragrafo() -> None:
    text = "Vendas: contato@empresa.example e suporte@empresa.example."
    found = find_emails(text)
    assert [candidate for candidate, _, _ in found] == [
        "contato@empresa.example",
        "suporte@empresa.example",
    ]


def test_caracter_invisivel_nao_e_removido_antes_do_regex() -> None:
    assert find_emails("contato\u200b@empresa.example") == []


def test_e_institucional_aceito() -> None:
    assert clean_email("contato@empresa.example") == ("contato@empresa.example", OK)


# --- R22: texto com cara de e-mail que não é contato ----------------------


@pytest.mark.parametrize(
    "texto",
    [
        "imagem logo@2x.png carregada",
        "icone sprite@3x.webp",
        "erro em 4f9a1c2b3d4e5f60718293a4b5c6d7e8@o123.ingest.monitor.example",
        "escreva para seuemail@exemplo.com.br",
        "formato: nome@dominio.com",
        "noreply@empresa.example",
        "no-reply@empresa.example",
        "postmaster@empresa.example",
        "abuse@empresa.example",
    ],
)
def test_exemplos_r22_nao_rendem_ok(texto: str) -> None:
    assert OK not in _verdicts(texto)


# --- R22: veredito de clean_email -----------------------------------------


@pytest.mark.parametrize(
    "local",
    [
        "noreply",
        "no-reply",
        "no_reply",
        "naoresponda",
        "nao-responda",
        "nao_responda",
        "donotreply",
        "do-not-reply",
        "mailer-daemon",
        "postmaster",
        "hostmaster",
        "abuse",
        "bounce",
        "bounces",
        "root",
        "null",
        "devnull",
    ],
)
def test_parte_local_tecnica(local: str) -> None:
    assert clean_email(f"{local}@empresa.example") == (None, TECHNICAL)


def test_parte_local_tecnica_com_maiusculas() -> None:
    assert clean_email("NoReply@Empresa.example") == (None, TECHNICAL)


@pytest.mark.parametrize(
    "dominio",
    [
        "exemplo.com",
        "exemplo.com.br",
        "example.com",
        "example.org",
        "example.net",
        "dominio.com",
        "dominio.com.br",
        "domain.com",
        "seudominio.com",
        "seudominio.com.br",
        "seusite.com.br",
    ],
)
def test_dominio_de_exemplo_e_lixo(dominio: str) -> None:
    assert clean_email(f"contato@{dominio}") == (None, JUNK)


@pytest.mark.parametrize(
    "extensao",
    [
        "png",
        "jpg",
        "jpeg",
        "gif",
        "webp",
        "svg",
        "bmp",
        "ico",
        "css",
        "js",
        "json",
        "map",
        "woff",
        "woff2",
        "ttf",
        "eot",
        "pdf",
        "html",
        "htm",
        "php",
        "asp",
    ],
)
def test_extensao_de_arquivo_e_lixo(extensao: str) -> None:
    assert clean_email(f"logo@x.{extensao}") == (None, JUNK)


def test_vinte_hexadecimais_na_parte_local_e_lixo() -> None:
    assert clean_email("abcdefabcdefabcdefab@empresa.example") == (None, JUNK)


def test_dezenove_hexadecimais_nao_e_lixo() -> None:
    assert clean_email("abcdefabcdefabcdefa@empresa.example") == (
        "abcdefabcdefabcdefa@empresa.example",
        OK,
    )


def test_mais_de_cem_caracteres_e_lixo() -> None:
    valor = "k" * 40 + "@" + "w" * 60 + "." + "w" * 20 + ".example"
    assert len(valor) > 100
    assert clean_email(valor) == (None, JUNK)


def test_exatamente_cem_caracteres_nao_e_lixo() -> None:
    valor = "k" * 40 + "@" + "w" * 51 + ".example"
    assert len(valor) == 100
    assert clean_email(valor) == (valor, OK)


def test_valor_que_normalize_email_rejeita_e_lixo() -> None:
    assert clean_email("a..b@empresa.example") == (None, JUNK)
    assert clean_email("x@localhost") == (None, JUNK)


@pytest.mark.parametrize(
    "texto",
    [
        "joão@empresa.example",
        "conceição.souza@empresa.example",
        "contato@mail.empresа.com.br",  # "а" cirílico
        "contato@empresa.example_x",
        "Ωcontato@empresa.example",
        "contato@empresa.exampleé",
    ],
)
def test_letra_unicode_colada_nas_bordas_nao_gera_endereco_parcial(texto: str) -> None:
    assert find_emails(texto) == []


def test_ponto_final_de_frase_continua_extraido() -> None:
    assert [c for c, _, _ in find_emails("Escreva para contato@empresa.com.br.")] == [
        "contato@empresa.com.br"
    ]
    assert [c for c, _, _ in find_emails("(contato@empresa.example), ou nós")] == [
        "contato@empresa.example"
    ]


def test_senha_em_url_com_usuario_nao_vira_email() -> None:
    from app.services.contact_extraction.emails import find_emails

    assert find_emails("veja https://ana:senha@intranet.example/x e ftp://u:p.q@host.example") == []
    assert [r for r, _, _ in find_emails("rh@empresa.com.br e a:b@c.example")] == [
        "rh@empresa.com.br",
        "a:b@c.example"[2:],
    ]


def test_senha_com_dois_pontos_na_url_com_credencial_nao_vira_email() -> None:
    from app.services.contact_extraction.emails import find_emails

    assert find_emails("veja https://a:b:senha@host.example/x") == []
    assert find_emails("veja https://a:senha@host.example/x") == []
    assert [m[0] for m in find_emails("fale senha@host.example")] == ["senha@host.example"]
