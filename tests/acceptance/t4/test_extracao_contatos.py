"""Steps de `extracao_contatos.feature` (spec 04 §7.3; plano T4-18).

Mundo próprio do cenário: sem a fixture `t4` e sem rede falsa. Os steps são síncronos e chamam
`extract_contacts` (pura). `NotImplementedError` propaga; outra exceção vai para `error`.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from pydantic import BaseModel
from pytest_bdd import given, parsers, scenarios, then, when

from app.domain.enums import ContactType, PageKind
from app.services.contact_extraction import ExtractionResult, SiteContact, extract_contacts
from tests.fixtures.t4 import build_fixtures

scenarios("t4/extracao_contatos.feature")

FIXTURES_T4 = Path(__file__).parents[2] / "fixtures" / "t4"
# Fixtures geradas por build_fixtures.build (spec 04 §9); os demais são arquivos versionados.
FIXTURES_GERADAS = frozenset(
    {
        "malicioso/lista_gigante.html",
        "malicioso/jsonld_profundo.html",
        "malicioso/jsonld_gigante.html",
    }
)
TAGS_DE_TRECHO = re.compile(r"<[A-Za-z/!]")
EXCERPT_MAX = 160
CAMPO_MAX = 320
CONTATOS_MAX_POR_TIPO = 50


@dataclass
class ExtracaoState:
    site_fqdn: str = ""
    captured_at: datetime | None = None
    html: str = ""
    result: ExtractionResult | None = None
    error: Exception | None = None


@pytest.fixture
def extracao() -> ExtracaoState:
    return ExtracaoState()


def _tipo_da_pagina(url: str) -> PageKind:
    caminho = urlsplit(url).path
    if caminho == "/":
        return PageKind.HOME
    if caminho == "/contato":
        return PageKind.CONTACT
    if caminho == "/sobre-nos":
        return PageKind.ABOUT
    return PageKind.OTHER


def _le_fixture(caminho: str) -> str:
    if caminho in FIXTURES_GERADAS:
        build_fixtures.build(FIXTURES_T4)
    arquivo = FIXTURES_T4 / caminho
    if not arquivo.exists():
        # spec §9: as fixtures de site ficam em tests/fixtures/t4/sites/<site>/
        arquivo = FIXTURES_T4 / "sites" / caminho
    return arquivo.read_bytes().decode("utf-8", errors="replace")


def _executa(extracao: ExtracaoState, html: str, url: str) -> None:
    assert extracao.captured_at is not None, "a data de captura precisa estar no Contexto"
    extracao.html = html
    try:
        extracao.result = extract_contacts(
            html,
            page_url=url,
            page_kind=_tipo_da_pagina(url),
            site_fqdn=extracao.site_fqdn,
            captured_at=extracao.captured_at,
        )
    except NotImplementedError:
        raise
    except Exception as erro:
        extracao.error = erro


def _resultado(extracao: ExtracaoState) -> ExtractionResult:
    assert extracao.error is None, f"a extração falhou: {type(extracao.error).__name__}"
    assert extracao.result is not None, "a extração não rodou"
    return extracao.result


def _do_valor(resultado: ExtractionResult, valor: str) -> list[SiteContact]:
    return [c for c in resultado.contacts if c.contact.normalized_value == valor]


def _um_do_valor(resultado: ExtractionResult, valor: str) -> SiteContact:
    achados = _do_valor(resultado, valor)
    assert len(achados) == 1, f"esperado um contato com o valor informado, achados {len(achados)}"
    return achados[0]


def _linha(contato: SiteContact) -> tuple[str, str, str]:
    return (
        contato.contact.type.value,
        contato.contact.normalized_value,
        contato.contact.source_type.value,
    )


def _textos(obj: object) -> Iterator[str]:
    """Todo texto do resultado, percorrendo dataclasses, Pydantic, tuplas, listas e dicionários."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, BaseModel):
        for nome in type(obj).model_fields:
            yield from _textos(getattr(obj, nome))
    elif dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        for campo in dataclasses.fields(obj):
            yield from _textos(getattr(obj, campo.name))
    elif isinstance(obj, Mapping):
        for chave, valor in obj.items():
            yield from _textos(chave)
            yield from _textos(valor)
    elif isinstance(obj, tuple | list | set | frozenset):
        for item in obj:
            yield from _textos(item)


# --- Dado ---------------------------------------------------------------------------------


@given(parsers.re(r'^o extrator configurado para o domínio "(?P<fqdn>[^"]*)"$'))
def _dado_extrator(fqdn: str, extracao: ExtracaoState) -> None:
    extracao.site_fqdn = fqdn


@given(parsers.re(r'^a data de captura "(?P<iso>[^"]*)"$'))
def _dado_data_captura(iso: str, extracao: ExtracaoState) -> None:
    extracao.captured_at = datetime.fromisoformat(iso)


@given(parsers.re(r"^o HTML '(?P<html>.*)'$"))
def _dado_html(html: str, extracao: ExtracaoState, request: pytest.FixtureRequest) -> None:
    # O pytest-bdd não substitui "<email>" dentro de 'href="mailto:<email>"' (lê o trecho
    # inteiro como nome de parâmetro); a troca é feita aqui com os valores do exemplo.
    exemplo: dict[str, str] = request.getfixturevalue("_pytest_bdd_example")
    for nome, valor in exemplo.items():
        html = html.replace(f"<{nome}>", valor)
    extracao.html = html


# --- Quando -------------------------------------------------------------------------------


@when(
    parsers.re(r'^o extrator processa a fixture "(?P<fixture>[^"]*)" com a URL "(?P<url>[^"]*)"$')
)
def _quando_fixture(fixture: str, url: str, extracao: ExtracaoState) -> None:
    _executa(extracao, _le_fixture(fixture), url)


@when(parsers.re(r'^o extrator processa esse HTML com a URL "(?P<url>[^"]*)"$'))
def _quando_html(url: str, extracao: ExtracaoState) -> None:
    _executa(extracao, extracao.html, url)


# --- Então: contatos ----------------------------------------------------------------------


@then("os contatos extraídos são exatamente:")
def _entao_contatos_exatos(datatable: list[list[str]], extracao: ExtracaoState) -> None:
    cabecalho, *linhas = datatable
    assert cabecalho == ["tipo", "valor", "fonte"]
    esperado = sorted(tuple(linha) for linha in linhas)
    obtido = sorted(_linha(c) for c in _resultado(extracao).contacts)
    assert obtido == esperado


@then("nenhum contato foi extraído")
def _entao_nenhum(extracao: ExtracaoState) -> None:
    assert _resultado(extracao).contacts == ()


@then(parsers.re(r'^o contato "(?P<valor>[^"]*)" aparece (?P<n>\d+) vez(?:es)?$'))
def _entao_aparece(valor: str, n: str, extracao: ExtracaoState) -> None:
    assert len(_do_valor(_resultado(extracao), valor)) == int(n)


@then(parsers.re(r'^a fonte do contato "(?P<valor>[^"]*)" é (?P<fonte>[A-Z_]+)$'))
def _entao_fonte(valor: str, fonte: str, extracao: ExtracaoState) -> None:
    contato = _um_do_valor(_resultado(extracao), valor)
    assert contato.contact.source_type.value == fonte


@then(parsers.re(r"^o único contato extraído é o (?P<tipo>EMAIL|PHONE) \"(?P<valor>[^\"]*)\"$"))
def _entao_unico(tipo: str, valor: str, extracao: ExtracaoState) -> None:
    contatos = _resultado(extracao).contacts
    assert len(contatos) == 1, f"esperado um contato, extraídos {len(contatos)}"
    assert _linha(contatos[0])[:2] == (tipo, valor)


@then(
    parsers.re(r'^o contato "(?P<valor>[^"]*)" tem looks_personal (?P<esperado>verdadeiro|falso)$')
)
def _entao_looks_personal(valor: str, esperado: str, extracao: ExtracaoState) -> None:
    contato = _um_do_valor(_resultado(extracao), valor)
    assert contato.contact.looks_personal is (esperado == "verdadeiro")


@then(parsers.re(r'^o contato "(?P<valor>[^"]*)" tem deobfuscated (?P<esperado>verdadeiro|falso)$'))
def _entao_deobfuscated(valor: str, esperado: str, extracao: ExtracaoState) -> None:
    contato = _um_do_valor(_resultado(extracao), valor)
    assert contato.contact.deobfuscated is (esperado == "verdadeiro")


@then(parsers.re(r"^nenhum contato com o valor \"(?P<valor>[^\"]*)\" foi extraído$"))
def _entao_nenhum_valor(valor: str, extracao: ExtracaoState) -> None:
    assert _do_valor(_resultado(extracao), valor) == []


@then(parsers.re(r"^no máximo (?P<n>\d+) contatos do tipo (?P<tipo>EMAIL|PHONE) foram extraídos$"))
def _entao_maximo_por_tipo(n: str, tipo: str, extracao: ExtracaoState) -> None:
    do_tipo = [c for c in _resultado(extracao).contacts if c.contact.type == ContactType(tipo)]
    assert len(do_tipo) <= int(n)


# --- Então: contadores e log --------------------------------------------------------------


@then(parsers.re(r"^o contador (?P<chave>\w+) vale (?P<n>\d+)$"))
def _entao_contador(chave: str, n: str, extracao: ExtracaoState) -> None:
    assert _resultado(extracao).counters.get(chave, 0) == int(n)


@then(parsers.re(r"^o contador (?P<chave>\w+) é maior que 0$"))
def _entao_contador_positivo(chave: str, extracao: ExtracaoState) -> None:
    assert _resultado(extracao).counters.get(chave, 0) > 0


@then(parsers.re(r'^o valor "(?P<valor>[^"]*)" não aparece no log$'))
def _entao_valor_fora_do_log(valor: str, log_lines: list[str]) -> None:
    assert not any(valor in linha for linha in log_lines)


# --- Então: evidência ---------------------------------------------------------------------


@then(
    parsers.re(
        r'^o trecho da evidência de "(?P<valor>[^"]*)" '
        r'(?P<presenca>não contém|contém) "(?P<trecho>[^"]*)"$'
    )
)
def _entao_trecho(valor: str, presenca: str, trecho: str, extracao: ExtracaoState) -> None:
    contato = _um_do_valor(_resultado(extracao), valor)
    assert (trecho in contato.excerpt) is (presenca == "contém")


@then(parsers.re(r'^toda evidência tem source_url "(?P<url>[^"]*)"$'))
def _entao_source_url(url: str, extracao: ExtracaoState) -> None:
    assert all(c.contact.page_url == url for c in _resultado(extracao).contacts)


@then(parsers.re(r'^toda evidência tem captured_at "(?P<iso>[^"]*)"$'))
def _entao_captured_at(iso: str, extracao: ExtracaoState) -> None:
    esperado = datetime.fromisoformat(iso)
    assert all(c.captured_at == esperado for c in _resultado(extracao).contacts)


@then("todo trecho de evidência tem entre 1 e 160 caracteres")
def _entao_tamanho_trecho(extracao: ExtracaoState) -> None:
    assert all(1 <= len(c.excerpt) <= EXCERPT_MAX for c in _resultado(extracao).contacts)


@then('nenhum trecho de evidência contém "<" seguido de nome de tag')
def _entao_sem_tag_no_trecho(extracao: ExtracaoState) -> None:
    assert not any(TAGS_DE_TRECHO.search(c.excerpt) for c in _resultado(extracao).contacts)


# --- Então: privacidade do resultado ------------------------------------------------------


@then(parsers.re(r'^nenhum campo do resultado contém "(?P<trecho>[^"]*)"$'))
def _entao_campo_sem_trecho(trecho: str, extracao: ExtracaoState) -> None:
    assert not any(trecho in t for t in _textos(_resultado(extracao)))


@then("nenhum campo do resultado tem mais de 320 caracteres")
def _entao_campo_tamanho(extracao: ExtracaoState) -> None:
    assert all(len(t) <= CAMPO_MAX for t in _textos(_resultado(extracao)))


@then("a extração termina sem erro")
def _entao_sem_erro(extracao: ExtracaoState) -> None:
    assert extracao.error is None
    assert extracao.result is not None
