"""Cenários Exportação de contatos (spec 08, §7.4).

Steps exclusivos deste `.feature`. Os compartilhados com outros `.feature` ficam em `conftest.py`.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from app.domain.enums import (
    ContactType,
    Department,
    DomainLinkStatus,
    DomainSource,
    Eligibility,
    PhoneLineType,
)
from app.repositories.models import CompanyDomainRow, CompanyRow, ContactRow
from app.services.export import contacts as export_contacts
from tests.acceptance.t8 import _http
from tests.acceptance.t8._banco import contar, em_tx
from tests.acceptance.t8.conftest import T8State, t8_app, t8_deps, t8_pepper
from tests.acceptance.t8.factories import (
    bulk_companies,
    contact_check,
    new_company,
    new_import,
    new_link,
    registry_record,
    set_evidence,
    site_contact,
)
from tests.fixtures.cnpj import CnpjFactory

scenarios("t8/exportacao_contatos.feature")

# Lista literal do R16 (spec 08, §6): as 23 colunas, na ordem da tabela.
CABECALHO_CONTATOS = [
    "cnpj",
    "razao_social",
    "nome_fantasia",
    "cidade",
    "uf",
    "tipo_contato",
    "valor",
    "departamento",
    "confianca_departamento",
    "origin",
    "dominio",
    "vinculo_origem",
    "vinculo_herdado",
    "url_evidencia",
    "evidencia_em",
    "status_validacao",
    "tipo_linha",
    "verificado_em",
    "score",
    "primeira_vez_em",
    "ultima_vez_em",
    "looks_personal",
    "deobfuscated",
]

# ---------- apoio ----------


def _empresa(t8: T8State, nome: str) -> Any:
    assert nome in t8.names, f"empresa {nome!r} não foi preparada no cenário"
    return t8.names[nome]


def _lote(t8: T8State, run: Any, now: datetime) -> UUID:
    """Importação do lote principal do cenário (`lote-A`), criada na primeira vez."""
    if "lote-A" not in t8.names:
        t8.names["lote-A"] = new_import(run, t8.session_factory, now=now)
    lote: UUID = t8.names["lote-A"]
    return lote


def _espiao_de_paginas(monkeypatch: pytest.MonkeyPatch, t8: T8State) -> None:
    """Anota em `t8.pages` o número de CNPJs distintos de cada página lida por `load_page`."""
    original = export_contacts.load_page
    t8.pages = []

    async def espiao(*args: Any, **kwargs: Any) -> Any:
        pagina = await original(*args, **kwargs)
        candidatos, _ = pagina
        t8.pages.append(len({candidato.cnpj for candidato in candidatos}))
        return pagina

    monkeypatch.setattr(export_contacts, "load_page", espiao)


def _mont_app(t8: T8State, deps: Any, settings: Any) -> Any:
    if t8.app is None:
        t8.app = t8_app(t8, t8_deps(t8, deps, settings))
    return t8.app


def _exporta(
    t8: T8State,
    deps: Any,
    settings: Any,
    run: Any,
    corpo: dict[str, Any],
    vezes: int = 1,
) -> None:
    """Pede a exportação (uma ou mais vezes) e guarda as respostas; exceção vai para `t8.error`."""
    app = _mont_app(t8, deps, settings)
    try:
        respostas = [
            _http.call(run, app, "POST", "/api/v1/exports", key=t8.api_key, json=corpo)
            for _ in range(vezes)
        ]
    except NotImplementedError:
        raise  # stub de outra tarefa: falha de verdade
    except Exception as exc:
        t8.error = exc
        t8.response = None
        t8.responses = []
        return
    t8.responses = respostas
    t8.response = respostas[-1]
    t8.error = None
    # os steps compartilhados do conftest leem o CSV daqui
    t8.raw = t8.response.content
    t8.csv_header, t8.csv_rows = None, []
    if t8.response.status_code == 200:
        t8.csv_header, t8.csv_rows = _http.parse_csv(t8.response)


def _resp(t8: T8State) -> httpx.Response:
    assert t8.response is not None, (
        f"a aplicação não devolveu resposta (exceção {type(t8.error).__name__})"
    )
    return t8.response


def _csv(t8: T8State) -> tuple[list[str], list[list[str]]]:
    return _http.parse_csv(_resp(t8))


def _coluna(cabecalho: list[str], nome: str) -> int:
    assert nome in cabecalho, f"coluna {nome!r} ausente do cabeçalho"
    return cabecalho.index(nome)


def _unica(linhas: list[list[str]], descricao: str) -> list[str]:
    assert len(linhas) == 1, f"{descricao}: esperava 1 linha, achei {len(linhas)}"
    return linhas[0]


def _do_valor(cabecalho: list[str], linhas: list[list[str]], valor: str) -> list[list[str]]:
    """Linhas cujo `valor` é o do texto (sem o apóstrofo de R18, se houver)."""
    i = _coluna(cabecalho, "valor")
    return [linha for linha in linhas if linha[i].removeprefix("'") == valor]


def _da_empresa(cabecalho: list[str], linhas: list[list[str]], cnpj: str) -> list[list[str]]:
    i = _coluna(cabecalho, "cnpj")
    return [linha for linha in linhas if linha[i] == cnpj]


def _registros_de_log(t8: T8State, evento: str) -> list[dict[str, Any]]:
    registros: list[dict[str, Any]] = []
    for linha in t8.log:
        try:
            registro = json.loads(linha)
        except json.JSONDecodeError:
            continue  # linha que não é JSON não é evento
        if isinstance(registro, dict) and registro.get("event") == evento:
            registros.append(registro)
    return registros


def _paginas_lidas(t8: T8State) -> list[int]:
    paginas = list(t8.pages or [])
    if paginas and paginas[-1] == 0:
        paginas.pop()  # página vazia final, que encerra a paginação
    return paginas


# ---------- Dado: empresas ----------


@given(parsers.re(r'^a empresa "(?P<nome>[^"]*)" com elegibilidade "(?P<elegibilidade>[^"]*)"$'))
def dado_empresa_com_elegibilidade(
    t8: T8State, run: Any, clock: Any, cnpj_factory: CnpjFactory, nome: str, elegibilidade: str
) -> None:
    t8.names[nome] = new_company(
        run,
        t8.session_factory,
        now=clock.now(),
        name=nome,
        cnpj=cnpj_factory.numeric(),
        import_id=_lote(t8, run, clock.now()),
        eligibility=Eligibility(elegibilidade),
    )


@given(
    parsers.re(
        r'^a empresa "(?P<nome>[^"]*)" ativa no cadastro, da mesma raiz de "(?P<raiz>[^"]*)"$'
    )
)
def dado_empresa_filial_da_mesma_raiz(
    t8: T8State, run: Any, clock: Any, cnpj_factory: CnpjFactory, nome: str, raiz: str
) -> None:
    t8.names[nome] = new_company(
        run,
        t8.session_factory,
        now=clock.now(),
        name=nome,
        cnpj=cnpj_factory.branch_of(_empresa(t8, raiz).cnpj),
        import_id=_lote(t8, run, clock.now()),
        eligibility=Eligibility.ELIGIBLE,
    )


@given(parsers.re(r'^a empresa "(?P<nome>[^"]*)" ativa no cadastro, de outra importação$'))
def dado_empresa_de_outra_importacao(
    t8: T8State, run: Any, clock: Any, cnpj_factory: CnpjFactory, nome: str
) -> None:
    outra = new_import(run, t8.session_factory, now=clock.now())
    t8.names[nome] = new_company(
        run,
        t8.session_factory,
        now=clock.now(),
        name=nome,
        cnpj=cnpj_factory.numeric(),
        import_id=outra,
        eligibility=Eligibility.ELIGIBLE,
    )


@given(parsers.re(r'^a empresa "(?P<nome>[^"]*)" tem a razão social (?P<literal>".*")$'))
def dado_empresa_com_razao_social(t8: T8State, run: Any, nome: str, literal: str) -> None:
    """SQL de teste: o valor chega ao banco sem limpeza (convenções dos steps)."""
    empresa = _empresa(t8, nome)
    valor = _http.decode_literal(literal)
    em_tx(
        run,
        t8.session_factory,
        lambda sessao: sessao.execute(
            update(CompanyRow).where(CompanyRow.id == empresa.id).values(legal_name=valor)
        ),
    )


@given(
    parsers.re(
        r"^o registro da Receita da empresa "
        r'"(?P<nome>[^"]*)" com domínio de e-mail "(?P<dominio>[^"]*)"$'
    )
)
def dado_registro_da_receita(t8: T8State, run: Any, clock: Any, nome: str, dominio: str) -> None:
    registry_record(
        run,
        t8.session_factory,
        now=clock.now(),
        cnpj=_empresa(t8, nome).cnpj,
        email_domain=dominio,
    )


@given(
    parsers.re(
        r'^nenhum contato armazenado para a empresa "(?P<nome>[^"]*)" nem para os seus domínios$'
    )
)
def dado_nenhum_contato_da_empresa(t8: T8State, run: Any, nome: str) -> None:
    """Confere que a empresa e os seus domínios não têm contato gravado."""
    empresa = _empresa(t8, nome)
    dominios = select(CompanyDomainRow.domain_id).where(CompanyDomainRow.company_id == empresa.id)
    assert contar(run, t8.session_factory, ContactRow, ContactRow.company_id == empresa.id) == 0
    assert contar(run, t8.session_factory, ContactRow, ContactRow.domain_id.in_(dominios)) == 0


# ---------- Dado: vínculos de domínio ----------


@given(
    parsers.re(
        r'^o domínio "(?P<fqdn>[^"]*)" com vínculo '
        r'CONFIRMED herdado para a empresa "(?P<nome>[^"]*)"$'
    )
)
def dado_dominio_herdado_para_empresa(
    t8: T8State, run: Any, clock: Any, fqdn: str, nome: str
) -> None:
    new_link(
        run,
        t8.session_factory,
        now=clock.now(),
        company_id=_empresa(t8, nome).id,
        fqdn=fqdn,
        status=DomainLinkStatus.CONFIRMED,
        source=DomainSource.GROUP,
        inherited=True,
    )


# ---------- Dado: contatos ----------


@given(
    parsers.re(
        r'^um contato de site "(?P<valor>[^"]*)" no '
        r'domínio "(?P<fqdn>[^"]*)" sem evidência associada$'
    )
)
def dado_contato_de_site_sem_evidencia(
    t8: T8State, run: Any, clock: Any, settings: Any, valor: str, fqdn: str
) -> None:
    _, t8.last_evidence_id = site_contact(
        run,
        t8.session_factory,
        now=clock.now(),
        valor=valor,
        fqdn=fqdn,
        pepper=t8_pepper(t8, settings),
        with_evidence=False,
    )
    t8.last_contact = valor


@given(
    parsers.re(
        r'^(?:o|um) contato de site "(?P<valor>[^"]*)" no domínio "(?P<fqdn>[^"]*)" '
        r'com verificação "(?P<status>[^"]*)"$'
    )
)
def dado_contato_de_site_com_verificacao(
    t8: T8State, run: Any, clock: Any, settings: Any, valor: str, fqdn: str, status: str
) -> None:
    pepper = t8_pepper(t8, settings)
    _, t8.last_evidence_id = site_contact(
        run, t8.session_factory, now=clock.now(), valor=valor, fqdn=fqdn, pepper=pepper
    )
    t8.last_contact = valor
    contact_check(
        run, t8.session_factory, now=clock.now(), valor=valor, status=status, pepper=pepper
    )


@given(
    parsers.re(
        r'^(?:o|um) contato de site "(?P<valor>[^"]*)" no domínio "(?P<fqdn>[^"]*)" '
        r'com verificação "(?P<status>[^"]*)" e tipo de linha "(?P<linha>[^"]*)"$'
    )
)
def dado_contato_de_site_com_verificacao_e_linha(
    t8: T8State,
    run: Any,
    clock: Any,
    settings: Any,
    valor: str,
    fqdn: str,
    status: str,
    linha: str,
) -> None:
    pepper = t8_pepper(t8, settings)
    _, t8.last_evidence_id = site_contact(
        run, t8.session_factory, now=clock.now(), valor=valor, fqdn=fqdn, pepper=pepper
    )
    t8.last_contact = valor
    contact_check(
        run,
        t8.session_factory,
        now=clock.now(),
        valor=valor,
        status=status,
        pepper=pepper,
        line_type=PhoneLineType(linha),
    )


@given(
    parsers.re(
        r'^o contato de site "(?P<valor>[^"]*)" no domínio "(?P<fqdn>[^"]*)" '
        r'com departamento "(?P<departamento>[^"]*)" e confiança (?P<confianca>\d+(?:\.\d+)?)$'
    )
)
def dado_contato_de_site_com_departamento(
    t8: T8State,
    run: Any,
    clock: Any,
    settings: Any,
    valor: str,
    fqdn: str,
    departamento: str,
    confianca: str,
) -> None:
    _, t8.last_evidence_id = site_contact(
        run,
        t8.session_factory,
        now=clock.now(),
        valor=valor,
        fqdn=fqdn,
        pepper=t8_pepper(t8, settings),
        department=Department(departamento),
        confidence=float(confianca),
    )
    t8.last_contact = valor


@given(
    parsers.re(r'^a evidência do contato em "(?P<url>[^"]*)" capturada em "(?P<instante>[^"]*)"$')
)
def dado_evidencia_do_contato(t8: T8State, run: Any, url: str, instante: str) -> None:
    assert t8.last_evidence_id is not None, "o contato anterior não tem evidência"
    set_evidence(
        run,
        t8.session_factory,
        evidence_id=t8.last_evidence_id,
        source_url=url,
        captured_at=datetime.fromisoformat(instante),
    )


# ---------- Dado: carga em massa, falha e score ----------


@given(parsers.re(r"^(?P<n>\d+) empresas ativas, cada uma com (?P<k>\d+) contatos? importados?$"))
def dado_carga_em_massa(
    t8: T8State,
    run: Any,
    clock: Any,
    settings: Any,
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
    n: str,
    k: str,
) -> None:
    _espiao_de_paginas(monkeypatch, t8)
    bulk_companies(
        run,
        t8.session_factory,
        now=clock.now(),
        n=int(n),
        contacts_each=int(k),
        import_id=_lote(t8, run, clock.now()),
        pepper=t8_pepper(t8, settings),
        cnpj_factory=cnpj_factory,
    )


class _VerificadorComFalhaDeBanco:
    """Dublê do verificador de supressão: toda consulta falha com erro de banco."""

    async def is_suppressed(self, contact_type: ContactType, normalized_value: str) -> bool:
        raise OperationalError("SELECT supressao", {}, Exception("banco indisponível"))

    async def filter_suppressed(self, items: Any) -> set[Any]:
        raise OperationalError("SELECT supressao", {}, Exception("banco indisponível"))


@given(parsers.re(r"^o verificador de supressão falha com erro de banco$"))
def dado_verificador_de_supressao_falha(t8: T8State) -> None:
    t8.suppression = _VerificadorComFalhaDeBanco()


@given(parsers.re(r"^a função de score fake devolve (?P<valor>\d+) para qualquer contato$"))
def dado_score_fixo(t8: T8State, valor: str) -> None:
    t8.scorer.modo = "fixo"
    t8.scorer.valor = int(valor)


@given(
    parsers.re(
        r'^a função de score fake devolve (?P<n1>\d+) para "(?P<v1>[^"]*)" '
        r'e (?P<n2>\d+) para "(?P<v2>[^"]*)"$'
    )
)
def dado_score_por_contato(t8: T8State, run: Any, n1: str, v1: str, n2: str, v2: str) -> None:
    """Modo confiança: grava `department_confidence = n/100` no contato (SQL de teste)."""
    t8.scorer.modo = "confiança"
    for valor, nota in ((v1, n1), (v2, n2)):
        _grava_confianca(run, t8.session_factory, valor, Decimal(nota) / Decimal(100))


def _grava_confianca(run: Any, sf: Any, valor: str, confianca: Decimal) -> None:
    async def _grava(sessao: Any) -> None:
        await sessao.execute(
            update(ContactRow)
            .where(ContactRow.normalized_value == valor)
            .values(department_confidence=confianca)
        )

    em_tx(run, sf, _grava)


# ---------- Quando ----------


@when(
    parsers.re(
        r"^o cliente autenticado exporta "
        r'"(?P<tipo>[^"]*)" com include_invalid (?P<valor>true|false)$'
    )
)
def quando_exporta_com_include_invalid(
    t8: T8State, deps: Any, settings: Any, run: Any, tipo: str, valor: str
) -> None:
    _exporta(t8, deps, settings, run, {"kind": tipo, "include_invalid": json.loads(valor)})


@when(parsers.re(r'^o cliente autenticado exporta "(?P<tipo>[^"]*)" com min_score (?P<n>\d+)$'))
def quando_exporta_com_min_score(
    t8: T8State, deps: Any, settings: Any, run: Any, tipo: str, n: str
) -> None:
    _exporta(t8, deps, settings, run, {"kind": tipo, "min_score": int(n)})


@when(
    parsers.re(
        r'^o cliente autenticado exporta "(?P<tipo>[^"]*)" '
        r'filtrando pela importação da empresa "(?P<nome>[^"]*)"$'
    )
)
def quando_exporta_filtrando_importacao(
    t8: T8State, deps: Any, settings: Any, run: Any, tipo: str, nome: str
) -> None:
    lote: UUID = _empresa(t8, nome).import_id
    _exporta(t8, deps, settings, run, {"kind": tipo, "import_id": str(lote)})


@when(parsers.re(r'^o cliente autenticado exporta "(?P<tipo>[^"]*)" duas vezes$'))
def quando_exporta_duas_vezes(t8: T8State, deps: Any, settings: Any, run: Any, tipo: str) -> None:
    _exporta(t8, deps, settings, run, {"kind": tipo}, vezes=2)


# ---------- Então: resposta e cabeçalhos HTTP ----------


@then(parsers.re(r'^a resposta não tem o cabeçalho "(?P<nome>[^"]*)"$'))
def entao_resposta_sem_cabecalho(t8: T8State, nome: str) -> None:
    assert nome not in _resp(t8).headers


@then(parsers.re(r'^o cabeçalho "(?P<nome>[^"]*)" começa com (?P<prefixo>".*")$'))
def entao_cabecalho_comeca_com(t8: T8State, nome: str, prefixo: str) -> None:
    esperado = _http.decode_literal(prefixo)
    assert esperado is not None
    assert _resp(t8).headers.get(nome, "").startswith(esperado)


# ---------- Então: cabeçalho e formato ----------


@then(parsers.re(r"^a primeira linha do CSV é o cabeçalho de contatos da spec$"))
def entao_cabecalho_de_contatos(t8: T8State) -> None:
    cabecalho, _ = _csv(t8)
    assert cabecalho == CABECALHO_CONTATOS


@then(parsers.re(r"^o cabeçalho do CSV tem (?P<n>\d+) colunas$"))
def entao_cabecalho_tem_n_colunas(t8: T8State, n: str) -> None:
    cabecalho, _ = _csv(t8)
    assert len(cabecalho) == int(n)


@then(parsers.re(r'^a coluna (?P<n>\d+) do cabeçalho é "(?P<nome>[^"]*)"$'))
def entao_coluna_n_do_cabecalho(t8: T8State, n: str, nome: str) -> None:
    cabecalho, _ = _csv(t8)
    assert cabecalho[int(n) - 1] == nome


@then(
    parsers.re(
        r'^as duas últimas colunas do cabeçalho são "(?P<primeira>[^"]*)" e "(?P<segunda>[^"]*)"$'
    )
)
def entao_duas_ultimas_colunas(t8: T8State, primeira: str, segunda: str) -> None:
    cabecalho, _ = _csv(t8)
    assert cabecalho[-2:] == [primeira, segunda]


@then(parsers.re(r'^o cabeçalho do CSV não tem a coluna "(?P<nome>[^"]*)"$'))
def entao_cabecalho_sem_coluna(t8: T8State, nome: str) -> None:
    cabecalho, _ = _csv(t8)
    assert nome not in cabecalho


@then(
    parsers.re(
        r"^o cabeçalho do CSV não tem coluna com "
        r'"(?P<a>[^"]*)", "(?P<b>[^"]*)" ou "(?P<c>[^"]*)" no nome$'
    )
)
def entao_cabecalho_sem_termos(t8: T8State, a: str, b: str, c: str) -> None:
    cabecalho, _ = _csv(t8)
    for termo in (a, b, c):
        assert not any(termo in nome for nome in cabecalho), f"coluna com {termo!r} no nome"


@then(parsers.re(r"^o CSV está em UTF-8 sem BOM$"))
def entao_csv_utf8_sem_bom(t8: T8State) -> None:
    bruto = _resp(t8).content
    assert not bruto.startswith(b"\xef\xbb\xbf")
    bruto.decode("utf-8")


@then(parsers.re(r"^o separador é vírgula e todas as células estão entre aspas duplas$"))
def entao_separador_e_aspas(t8: T8State) -> None:
    texto = _resp(t8).content.decode("utf-8")
    for linha in texto.split("\r\n")[:-1]:
        assert linha.startswith('"'), "linha sem aspa inicial"
        assert linha.endswith('"'), "linha sem aspa final"
    cabecalho, linhas = _csv(t8)
    saida = io.StringIO()
    csv.writer(saida, quoting=csv.QUOTE_ALL, lineterminator="\r\n").writerows([cabecalho, *linhas])
    assert saida.getvalue() == texto, "reescrever com aspas em tudo não reproduz o arquivo"


@then(parsers.re(r"^as linhas terminam com CRLF$"))
def entao_linhas_crlf(t8: T8State) -> None:
    texto = _resp(t8).content.decode("utf-8")
    assert texto.endswith("\r\n")
    assert texto.count("\n") == texto.count("\r\n")


@then(parsers.re(r'^o CNPJ da empresa "(?P<nome>[^"]*)" sai com 14 caracteres, como texto$'))
def entao_cnpj_com_14_caracteres(t8: T8State, nome: str) -> None:
    cnpj = _empresa(t8, nome).cnpj
    cabecalho, linhas = _csv(t8)
    linha = _unica(_da_empresa(cabecalho, linhas, cnpj), f"empresa {nome}")
    celula = linha[_coluna(cabecalho, "cnpj")]
    assert len(celula) == 14
    assert celula == cnpj


@then(parsers.re(r"^os dois arquivos são idênticos byte a byte$"))
def entao_dois_arquivos_identicos(t8: T8State) -> None:
    assert len(t8.responses) == 2, "a exportação não foi pedida duas vezes"
    assert t8.responses[0].content == t8.responses[1].content


@then(
    parsers.re(
        r'^as linhas estão ordenadas por "(?P<a>[^"]*)", '
        r'depois "(?P<b>[^"]*)", depois "(?P<c>[^"]*)"$'
    )
)
def entao_linhas_ordenadas(t8: T8State, a: str, b: str, c: str) -> None:
    cabecalho, linhas = _csv(t8)
    indices = [_coluna(cabecalho, nome) for nome in (a, b, c)]
    chaves = [tuple(linha[i] for i in indices) for linha in linhas]
    assert chaves == sorted(chaves)


# ---------- Então: conteúdo ----------


@then(parsers.re(r'^o CSV tem (?P<n>\d+) linhas? de dados com valor "(?P<valor>[^"]*)"$'))
def entao_csv_tem_n_linhas_com_valor(t8: T8State, n: str, valor: str) -> None:
    cabecalho, linhas = _csv(t8)
    assert len(_do_valor(cabecalho, linhas, valor)) == int(n)


@then(
    parsers.re(
        r'^o CSV tem a linha da empresa "(?P<nome>[^"]*)" com valor "(?P<valor>[^"]*)" '
        r'e domínio "(?P<dominio>[^"]*)"$'
    )
)
def entao_csv_tem_linha_da_empresa_com_dominio(
    t8: T8State, nome: str, valor: str, dominio: str
) -> None:
    cabecalho, linhas = _csv(t8)
    candidatas = [
        linha
        for linha in _da_empresa(cabecalho, linhas, _empresa(t8, nome).cnpj)
        if linha[_coluna(cabecalho, "valor")].removeprefix("'") == valor
        and linha[_coluna(cabecalho, "dominio")] == dominio
    ]
    _unica(candidatas, f"linha da empresa {nome} com {valor}")


@then(
    parsers.re(
        r'^a linha da empresa "(?P<nome>[^"]*)" tem '
        r'"(?P<coluna>[^"]*)" igual a "(?P<esperado>[^"]*)"$'
    )
)
def entao_linha_da_empresa_tem(t8: T8State, nome: str, coluna: str, esperado: str) -> None:
    cabecalho, linhas = _csv(t8)
    linha = _unica(_da_empresa(cabecalho, linhas, _empresa(t8, nome).cnpj), f"empresa {nome}")
    assert linha[_coluna(cabecalho, coluna)] == esperado


@then(
    parsers.re(
        r'^a linha de "(?P<valor>[^"]*)" tem "(?P<coluna>[^"]*)" igual a "(?P<esperado>[^"]*)"$'
    )
)
def entao_linha_de_valor_tem(t8: T8State, valor: str, coluna: str, esperado: str) -> None:
    cabecalho, linhas = _csv(t8)
    linha = _unica(_do_valor(cabecalho, linhas, valor), f"linha de {valor}")
    assert linha[_coluna(cabecalho, coluna)] == esperado


@then(parsers.re(r'^a linha de "(?P<valor>[^"]*)" tem as colunas$'))
def entao_linha_de_valor_tem_as_colunas(
    t8: T8State, valor: str, datatable: list[list[str]]
) -> None:
    cabecalho, linhas = _csv(t8)
    linha = _unica(_do_valor(cabecalho, linhas, valor), f"linha de {valor}")
    for coluna, esperado in datatable[1:]:  # a primeira linha da tabela é o cabeçalho
        assert linha[_coluna(cabecalho, coluna)] == esperado, f"coluna {coluna}"


@then(parsers.re(r'^essa linha tem "(?P<coluna>[^"]*)" igual a "(?P<esperado>[^"]*)"$'))
def entao_essa_linha_tem(t8: T8State, coluna: str, esperado: str) -> None:
    cabecalho, linhas = _csv(t8)
    linha = _unica(linhas, "a única linha de dados")
    assert linha[_coluna(cabecalho, coluna)] == esperado


@then(parsers.re(r'^a célula "(?P<coluna>[^"]*)" dessa linha é (?P<literal>".*")$'))
def entao_celula_dessa_linha(t8: T8State, coluna: str, literal: str) -> None:
    cabecalho, linhas = _csv(t8)
    linha = _unica(linhas, "a única linha de dados")
    assert linha[_coluna(cabecalho, coluna)] == _http.decode_literal(literal)


@then(
    parsers.re(r'^a célula "(?P<coluna>[^"]*)" da empresa "(?P<nome>[^"]*)" é (?P<literal>".*")$')
)
def entao_celula_da_empresa(t8: T8State, coluna: str, nome: str, literal: str) -> None:
    cabecalho, linhas = _csv(t8)
    linha = _unica(_da_empresa(cabecalho, linhas, _empresa(t8, nome).cnpj), f"empresa {nome}")
    assert linha[_coluna(cabecalho, coluna)] == _http.decode_literal(literal)


@then(parsers.re(r"^a linha tem exatamente o número de colunas do cabeçalho$"))
def entao_linha_com_numero_de_colunas(t8: T8State) -> None:
    cabecalho, linhas = _csv(t8)
    assert linhas, "não há linha de dados"
    assert all(len(linha) == len(cabecalho) for linha in linhas)


@then(parsers.re(r'^os valores distintos da coluna "(?P<coluna>[^"]*)" são (?P<lista>.+)$'))
def entao_valores_distintos(t8: T8State, coluna: str, lista: str) -> None:
    cabecalho, linhas = _csv(t8)
    i = _coluna(cabecalho, coluna)
    esperados = set(re.split(r", | e ", lista))
    assert {linha[i] for linha in linhas} == esperados


@then(parsers.re(r'^o valor "(?P<valor>[^"]*)" aparece no CSV$'))
def entao_valor_aparece_no_csv(t8: T8State, valor: str) -> None:
    assert valor in _resp(t8).content.decode("utf-8")


@then(parsers.re(r'^os valores (?P<lista>".*") não aparecem no CSV$'))
def entao_valores_nao_aparecem_no_csv(t8: T8State, lista: str) -> None:
    texto = _resp(t8).content.decode("utf-8")
    for valor in re.findall(r'"([^"]*)"', lista):
        assert valor not in texto, "um valor que não pode sair no CSV saiu"


@then(parsers.re(r"^nenhuma linha de dados é entregue$"))
def entao_nenhuma_linha_entregue(t8: T8State) -> None:
    if t8.response is None:
        return  # a exceção escapou antes de o corpo chegar ao cliente
    _, linhas = _csv(t8)
    assert linhas == []


@then(parsers.re(r"^o leitor de exportação buscou as linhas em pelo menos (?P<n>\d+) páginas$"))
def entao_leitor_buscou_paginas(t8: T8State, n: str) -> None:
    assert len(_paginas_lidas(t8)) >= int(n)


@then(parsers.re(r"^nenhuma página teve mais de (?P<n>\d+) empresas$"))
def entao_nenhuma_pagina_passou_do_limite(t8: T8State, n: str) -> None:
    assert all(total <= int(n) for total in _paginas_lidas(t8))


@then(
    parsers.re(r'^o log da exportação conta (?P<n>\d+) linhas? excluídas? por "(?P<motivo>[^"]*)"$')
)
def entao_log_conta_excluidas(t8: T8State, n: str, motivo: str) -> None:
    registros = _registros_de_log(t8, "export.completed")
    assert registros, "o log não tem export.completed"
    excluidas = registros[-1].get("excluded") or {}
    assert excluidas.get(motivo, 0) == int(n)


@then(
    parsers.re(
        r'^o log registra o evento "(?P<evento>[^"]*)" com "(?P<campo>[^"]*)" (?P<valor>\d+)$'
    )
)
def entao_log_registra_evento_com_campo(t8: T8State, evento: str, campo: str, valor: str) -> None:
    registros = _registros_de_log(t8, evento)
    assert any(registro.get(campo) == int(valor) for registro in registros)


@then(parsers.re(r"^a função de score fake foi chamada (?P<n>\d+) vez$"))
def entao_score_foi_chamado(t8: T8State, n: str) -> None:
    assert len(t8.scorer.calls) == int(n)
