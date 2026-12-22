"""Fixtures normais e de robots (spec 04 §9, "Normais")."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "t4"
SENTINELA = "SENTINELA-HTML-NAO-PERSISTIR"

TABELA: tuple[str, ...] = (
    "sites/site_normal/home.html",
    "sites/site_normal/contato.html",
    "sites/site_normal/atendimento.html",
    "sites/site_normal/sobre-nos.html",
    "sites/site_normal/trabalhe-conosco.html",
    "sites/site_ancoras/home.html",
    "sites/site_ancoras/p17.html",
    "sites/site_ancoras/p23.html",
    "sites/site_sem_links/home.html",
    "sites/site_muitos_links/home.html",
    "sites/site_links_externos/home.html",
    "sites/site_spa/home.html",
    "sites/site_minimo/home.html",
    "robots/bloqueia_contato.txt",
    "robots/bloqueia_tudo.txt",
    "robots/bloqueia_nosso_bot.txt",
    "robots/crawl_delay_5.txt",
    "robots/crawl_delay_60.txt",
)

LINKS_HOME_NORMAL: tuple[str, ...] = (
    "/contato",
    "/atendimento",
    "/sobre-nos",
    "/trabalhe-conosco",
    "/blog",
    "/produtos",
    "/login",
    "/catalogo.pdf",
)


class _Lido(HTMLParser):
    """Coleta o que interessa ao teste sem executar nada da página."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hrefs: list[str] = []
        self.a_count = 0
        self.ids: set[str] = set()
        self.classes: list[str] = []
        self.comentarios: list[str] = []
        self.scripts_src: list[str] = []
        self.scripts_ld_json: list[str] = []
        self.tem_noscript = False
        self.texto: list[str] = []
        self._ignorar = 0
        self._ld_json = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        dados = {k: (v or "") for k, v in attrs}
        if tag == "a":
            self.a_count += 1
            if "href" in dados:
                self.hrefs.append(dados["href"])
        if "id" in dados:
            self.ids.add(dados["id"])
        if "class" in dados:
            self.classes.append(dados["class"])
        if tag == "noscript":
            self.tem_noscript = True
        if tag == "script":
            if "src" in dados:
                self.scripts_src.append(dados["src"])
            self._ld_json = dados.get("type") == "application/ld+json"
            self._ignorar += 1
        if tag == "style":
            self._ignorar += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._ignorar:
            self._ignorar -= 1
        if tag == "script":
            self._ld_json = False

    def handle_data(self, data: str) -> None:
        if self._ld_json:
            self.scripts_ld_json.append(data)
        if not self._ignorar:
            self.texto.append(data)

    def handle_comment(self, data: str) -> None:
        self.comentarios.append(data)


def _bytes(rel: str) -> bytes:
    return (FIXTURES / rel).read_bytes()


def _texto(rel: str) -> str:
    return _bytes(rel).decode("utf-8")


def _lido(rel: str) -> _Lido:
    parser = _Lido()
    parser.feed(_texto(rel))
    parser.close()
    return parser


def _visivel(parser: _Lido) -> str:
    return " ".join("".join(parser.texto).split())


def _json_ld(parser: _Lido) -> list[Any]:
    return [json.loads(bloco) for bloco in parser.scripts_ld_json]


@pytest.mark.parametrize("rel", TABELA)
def test_arquivo_existe_e_e_utf8(rel: str) -> None:
    caminho = FIXTURES / rel
    assert caminho.is_file(), rel
    _bytes(rel).decode("utf-8", errors="strict")


def test_home_normal_tem_os_oito_links_da_tabela() -> None:
    parser = _lido("sites/site_normal/home.html")
    faltando = [href for href in LINKS_HOME_NORMAL if href not in parser.hrefs]
    assert faltando == []


def test_home_normal_tem_sentinela_em_comentario_e_em_class() -> None:
    parser = _lido("sites/site_normal/home.html")
    assert any(SENTINELA in comentario for comentario in parser.comentarios)
    assert SENTINELA in parser.classes


def test_home_normal_tem_mais_de_200_caracteres_fora_de_tags() -> None:
    parser = _lido("sites/site_normal/home.html")
    assert len(_visivel(parser)) > 200


def test_contato_tem_os_itens_da_tabela() -> None:
    texto = _texto("sites/site_normal/contato.html")
    parser = _lido("sites/site_normal/contato.html")

    # 1. mailto exato
    assert "mailto:contato@empresa.example" in texto
    # 2. texto comercial
    assert "Comercial: vendas@empresa.example" in texto
    # 3. tel: com texto visível
    assert "tel:+552135550100" in texto
    assert "(21) 3555-0100" in texto
    # 4. texto SAC
    assert "SAC: 0800 701 0000" in texto
    # 5. JSON-LD ContactPoint
    contatos = [
        bloco
        for bloco in _json_ld(parser)
        if isinstance(bloco, dict) and bloco.get("@type") == "ContactPoint"
    ]
    assert len(contatos) == 1
    contato = contatos[0]
    assert contato["contactType"] == "customer service"
    assert contato["email"] == "sac@empresa.example"
    assert contato["telephone"] == "+55 21 3555-0199"
    # 6. sentinela em atributo e comentário
    assert SENTINELA in parser.classes
    assert any(SENTINELA in comentario for comentario in parser.comentarios)


def test_contato_nao_tem_nenhum_outro_arroba_nem_tel() -> None:
    texto = _texto("sites/site_normal/contato.html")
    # Endereços: contato@ (mailto), vendas@ (texto), sac@ (JSON-LD).
    # "@context" e "@type" são palavras-chave do JSON-LD, não e-mails.
    enderecos = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", texto)
    assert sorted(enderecos) == [
        "contato@empresa.example",
        "sac@empresa.example",
        "vendas@empresa.example",
    ]
    assert texto.count("tel:") == 1


def test_spa_tem_root_quatro_scripts_noscript_e_pouco_texto() -> None:
    parser = _lido("sites/site_spa/home.html")
    assert "root" in parser.ids
    assert len(parser.scripts_src) == 4
    assert parser.tem_noscript
    assert len(_visivel(parser)) < 200


def test_muitos_links_tem_quarenta_ancoras() -> None:
    parser = _lido("sites/site_muitos_links/home.html")
    assert parser.a_count == 40


def test_nenhum_arquivo_tem_email_fora_de_example() -> None:
    padrao = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+)")
    for rel in TABELA:
        for dominio in padrao.findall(_texto(rel)):
            assert dominio.endswith(".example"), (rel, dominio)
