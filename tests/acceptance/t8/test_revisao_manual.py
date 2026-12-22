"""Steps de `revisao_manual.feature` (spec 08, §7.5; R20 a R22; plano T8-09).

Os steps compartilhados (Contexto, exportação, `o CSV tem …`, `o valor … não aparece no CSV`,
`nenhum provedor foi chamado`) vêm do `conftest.py`. Aqui fica o que só este `.feature` usa.
Steps são síncronos: o assíncrono passa por `run` e por `em_tx`.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.domain.enums import DecidedBy, DomainLinkKind, DomainLinkStatus, DomainSource
from app.domain.models import ReviewDecisionRow
from app.repositories import companies as companies_repo
from app.repositories import company_domains as links_repo
from app.repositories import domains as domains_repo
from app.repositories.models import CompanyDomainRow, CompanyRow, JobItemRow
from app.services.ingestion.reader import iter_batches, open_review_csv
from app.services.ingestion.review_decisions import to_decision_row
from app.services.review.applier import apply_decisions
from tests.acceptance.t8 import _http
from tests.acceptance.t8._banco import contar, em_tx
from tests.acceptance.t8.factories import link_evidence, new_link

scenarios("t8/revisao_manual.feature")

# Cabeçalho da fila de revisão (spec 08, R20, tabela de 19 colunas, na ordem da tabela).
CABECALHO_FILA: tuple[str, ...] = (
    "company_domain_id",
    "cnpj",
    "razao_social",
    "nome_fantasia",
    "cidade",
    "uf",
    "dominio",
    "tipo_vinculo",
    "vinculo_origem",
    "decidido_por",
    "confianca",
    "motivos",
    "urls_evidencia",
    "trecho_evidencia",
    "dominio_compartilhado",
    "versao_regra",
    "verificado_em",
    "decisao",
    "motivo_decisao",
)

_MOTIVO_REJEICAO = r"REVIEW_[A-Z_]+"
_PAR = re.compile(r'"([^"]*)" igual a "([^"]*)"')
_ASPAS = re.compile(r'"([^"]*)"')
_PARES = r'"[^"]*" igual a "[^"]*"(?: e "[^"]*" igual a "[^"]*")*'

# Vínculo extra criado pelo defeito "para um vínculo com status … por regra" (R21).
_DOMINIO_POR_REGRA: dict[str, tuple[str, DomainSource, str]] = {
    "CONFIRMED": ("regra-confirmado.example", DomainSource.INFORMED, "REJEITAR"),
    "REJECTED": ("regra-rejeitado.example", DomainSource.HEURISTIC, "CONFIRMAR"),
}


# ---------- auxiliares ----------


def _resposta(t8: Any) -> Any:
    assert t8.response is not None, "a aplicação não devolveu resposta"
    return t8.response


def _primeira_linha(t8: Any) -> dict[str, str]:
    cabecalho, linhas = _http.parse_csv(_resposta(t8))
    assert linhas, "o CSV não tem linha de dados"
    return dict(zip(cabecalho, linhas[0], strict=False))


def _id_vinculo_revisao(t8: Any) -> UUID:
    assert t8.review_link_id is not None, "o vínculo em revisão não foi criado"
    return UUID(str(t8.review_link_id))


def _acrescenta(t8: Any, company_domain_id: str, decisao: str, note: str | None = None) -> None:
    """Põe uma linha de decisão no fim da lista; a linha 1 é o cabeçalho, então começa em 2."""
    atuais: list[ReviewDecisionRow] = list(t8.decision_rows or [])
    atuais.append(
        ReviewDecisionRow(
            line=len(atuais) + 2,
            company_domain_id=company_domain_id,
            decision_raw=decisao,
            note=note,
        )
    )
    t8.decision_rows = atuais


def _aplica(run: Callable[..., Any], t8: Any, clock: FrozenClock) -> None:
    linhas = list(t8.decision_rows or [])
    agora = clock.now()
    t8.report = em_tx(run, t8.session_factory, lambda s: apply_decisions(s, linhas, now=agora))


def _resultados(t8: Any) -> tuple[Any, ...]:
    assert t8.report is not None, "as decisões não foram aplicadas"
    outcomes: tuple[Any, ...] = t8.report.outcomes
    return outcomes


async def _vinculo_por_dominio(
    session: AsyncSession, company_id: UUID, fqdn: str
) -> CompanyDomainRow | None:
    dominio = await domains_repo.get_domain_by_fqdn(session, fqdn)
    if dominio is None:
        return None
    return await links_repo.get_link(session, company_id, dominio.id, DomainLinkKind.WEBSITE)


async def _vinculo_por_id(session: AsyncSession, link_id: UUID) -> CompanyDomainRow | None:
    return await session.get(CompanyDomainRow, link_id)


async def _empresa_por_id(session: AsyncSession, company_id: UUID) -> CompanyRow | None:
    return await companies_repo.get_company(session, company_id)


def _vinculo(run: Callable[..., Any], t8: Any, nome: str, fqdn: str) -> CompanyDomainRow:
    empresa: CompanyRow = t8.names[nome]
    achado = em_tx(run, t8.session_factory, lambda s: _vinculo_por_dominio(s, empresa.id, fqdn))
    assert achado is not None, f"a empresa {nome} não tem vínculo com {fqdn}"
    return achado


def _vinculo_revisao(run: Callable[..., Any], t8: Any) -> CompanyDomainRow:
    link_id = _id_vinculo_revisao(t8)
    achado = em_tx(run, t8.session_factory, lambda s: _vinculo_por_id(s, link_id))
    assert achado is not None, "o vínculo em revisão sumiu do banco"
    return achado


def _empresa(run: Callable[..., Any], t8: Any, nome: str) -> CompanyRow:
    empresa: CompanyRow = t8.names[nome]
    atual = em_tx(run, t8.session_factory, lambda s: _empresa_por_id(s, empresa.id))
    assert atual is not None, f"a empresa {nome} não existe no banco"
    return atual


async def _grava_motivos(session: AsyncSession, link_id: UUID, motivos: list[str]) -> None:
    await session.execute(
        update(CompanyDomainRow).where(CompanyDomainRow.id == link_id).values(reasons=motivos)
    )


# ---------- Contexto e Dado ----------


@given(parsers.re(r'^o vínculo em revisão tem os motivos (?P<motivos>"[^"]*"(?: e "[^"]*")*)$'))
def motivos_do_vinculo_em_revisao(run: Callable[..., Any], t8: Any, motivos: str) -> None:
    lista = _ASPAS.findall(motivos)
    link_id = _id_vinculo_revisao(t8)
    em_tx(run, t8.session_factory, lambda s: _grava_motivos(s, link_id, lista))


@given(
    parsers.re(
        r'^o vínculo em revisão tem a evidência "(?P<url>[^"]*)" com trecho "(?P<trecho>[^"]*)"$'
    )
)
def evidencia_do_vinculo_em_revisao(
    run: Callable[..., Any], t8: Any, clock: FrozenClock, url: str, trecho: str
) -> None:
    link = _vinculo_revisao(run, t8)
    link_evidence(
        run,
        t8.session_factory,
        now=clock.now(),
        link=link,
        source_url=url,
        excerpt=trecho,
    )


@given(
    parsers.re(r'^uma linha de decisão para o vínculo em revisão com decisao "(?P<decisao>[^"]*)"$')
)
def linha_de_decisao_para_revisao(t8: Any, decisao: str) -> None:
    _acrescenta(t8, str(_id_vinculo_revisao(t8)), decisao)


@given(
    parsers.re(
        r'^uma linha de decisão para o vínculo em revisão com decisao "(?P<decisao>[^"]*)"'
        r' e motivo_decisao "(?P<motivo>[^"]*)"$'
    )
)
def linha_de_decisao_com_motivo(t8: Any, decisao: str, motivo: str) -> None:
    _acrescenta(t8, str(_id_vinculo_revisao(t8)), decisao, note=motivo)


@given(
    parsers.re(
        r"^uma segunda linha de decisão válida para o vínculo em revisão"
        r' com decisao "(?P<decisao>[^"]*)"$'
    )
)
def segunda_linha_valida_para_revisao(t8: Any, decisao: str) -> None:
    _acrescenta(t8, str(_id_vinculo_revisao(t8)), decisao)


@given(
    parsers.re(
        r'^uma segunda linha de decisão para o mesmo vínculo com decisao "(?P<decisao>[^"]*)"$'
    )
)
def segunda_linha_mesmo_vinculo(t8: Any, decisao: str) -> None:
    _acrescenta(t8, str(_id_vinculo_revisao(t8)), decisao)


@given(
    parsers.re(r'^uma nova linha de decisão para o mesmo vínculo com decisao "(?P<decisao>[^"]*)"$')
)
def nova_linha_mesmo_vinculo(t8: Any, decisao: str) -> None:
    t8.decision_rows = []  # a correção substitui a lista, não acrescenta à anterior
    _acrescenta(t8, str(_id_vinculo_revisao(t8)), decisao)


@given(parsers.re(r'^uma linha de decisão com company_domain_id "(?P<valor>[^"]*)"$'))
def linha_com_id_malformado(t8: Any, valor: str) -> None:
    _acrescenta(t8, valor, "CONFIRMAR")


@given(parsers.re(r"^uma linha de decisão com company_domain_id inexistente$"))
def linha_com_id_inexistente(t8: Any) -> None:
    _acrescenta(t8, str(uuid.uuid4()), "CONFIRMAR")


@given(parsers.re(r'^uma linha de decisão com decisao "(?P<decisao>[^"]*)"$'))
def linha_com_decisao_invalida(t8: Any, decisao: str) -> None:
    _acrescenta(t8, str(_id_vinculo_revisao(t8)), decisao)


@given(parsers.re(r"^uma linha de decisão com motivo_decisao de 501 caracteres$"))
def linha_com_motivo_longo(t8: Any) -> None:
    _acrescenta(t8, str(_id_vinculo_revisao(t8)), "CONFIRMAR", note="a" * 501)


@given(
    parsers.re(
        r"^uma linha de decisão para um vínculo com status"
        r" (?P<status>CONFIRMED|REJECTED) por regra$"
    )
)
def linha_de_vinculo_decidido_por_regra(
    run: Callable[..., Any], t8: Any, clock: FrozenClock, status: str
) -> None:
    fqdn, origem, decisao = _DOMINIO_POR_REGRA[status]
    empresa: CompanyRow = t8.names["Alfa"]
    link = new_link(
        run,
        t8.session_factory,
        now=clock.now(),
        company_id=empresa.id,
        fqdn=fqdn,
        status=DomainLinkStatus(status),
        source=origem,
        decided_by=DecidedBy.RULE,
    )
    _acrescenta(t8, str(link.id), decisao)


@given(parsers.re(r'^a empresa "(?P<nome>[^"]*)" nunca passou pela busca paga$'))
def empresa_nunca_buscou(run: Callable[..., Any], t8: Any, nome: str) -> None:
    assert _empresa(run, t8, nome).last_search_at is None


@given(parsers.re(r'^a empresa "(?P<nome>[^"]*)" já passou pela busca paga$'))
def empresa_ja_buscou(run: Callable[..., Any], t8: Any, clock: FrozenClock, nome: str) -> None:
    empresa: CompanyRow = t8.names[nome]
    agora = clock.now()
    em_tx(
        run,
        t8.session_factory,
        lambda s: companies_repo.mark_searched(s, empresa.id, now=agora),
    )


@given(
    parsers.re(
        r'^a empresa "(?P<nome>[^"]*)" tem outro vínculo (?P<status>CONFIRMED|REVIEW_REQUIRED)'
        r' com "(?P<fqdn>[^"]*)"$'
    )
)
def empresa_tem_outro_vinculo(
    run: Callable[..., Any], t8: Any, clock: FrozenClock, nome: str, status: str, fqdn: str
) -> None:
    empresa: CompanyRow = t8.names[nome]
    origem = DomainSource.INFORMED if status == "CONFIRMED" else DomainSource.HEURISTIC
    new_link(
        run,
        t8.session_factory,
        now=clock.now(),
        company_id=empresa.id,
        fqdn=fqdn,
        status=DomainLinkStatus(status),
        source=origem,
        decided_by=DecidedBy.RULE,
    )


@given(
    parsers.re(
        r'^o revisor preencheu "(?P<coluna>[^"]*)" com "(?P<valor>[^"]*)"'
        r' na linha do domínio "(?P<fqdn>[^"]*)"$'
    )
)
def revisor_preencheu_linha(t8: Any, coluna: str, valor: str, fqdn: str) -> None:
    """Preenche a célula na fila exportada (bytes da resposta) e guarda o arquivo em `t8.raw`."""
    texto = _resposta(t8).content.decode("utf-8")
    primeira = texto.split("\n", 1)[0]
    delimitador = ";" if ";" in primeira and "," not in primeira else ","
    linhas = list(csv.reader(io.StringIO(texto, newline=""), delimiter=delimitador))
    cabecalho, dados = linhas[0], linhas[1:]
    indice_dominio = cabecalho.index("dominio")
    indice_coluna = cabecalho.index(coluna)
    alterou = False
    for linha in dados:
        if linha[indice_dominio] == fqdn:
            linha[indice_coluna] = valor
            alterou = True
    assert alterou, f"a fila exportada não tem linha do domínio {fqdn}"
    saida = io.StringIO(newline="")
    csv.writer(saida, delimiter=delimitador, lineterminator="\n").writerows(linhas)
    t8.raw = saida.getvalue().encode("utf-8")


@given(parsers.re(r"^as decisões já foram aplicadas uma vez$"))
def decisoes_ja_aplicadas(run: Callable[..., Any], t8: Any, clock: FrozenClock) -> None:
    _aplica(run, t8, clock)
    assert t8.report.rejected == 0, "a primeira aplicação devia aceitar as linhas"
    t8.snapshot = _vinculo_revisao(run, t8).checked_at
    clock.advance(60)


# ---------- Quando ----------


@when(parsers.re(r"^as decisões são aplicadas$"))
def decisoes_sao_aplicadas(run: Callable[..., Any], t8: Any, clock: FrozenClock) -> None:
    _aplica(run, t8, clock)


@when(parsers.re(r"^o arquivo preenchido é convertido em linhas de decisão e aplicado$"))
def arquivo_preenchido_convertido_e_aplicado(
    run: Callable[..., Any], t8: Any, clock: FrozenClock, tmp_path: Path
) -> None:
    assert t8.raw is not None, "o revisor ainda não preencheu o arquivo"
    caminho = tmp_path / "decisoes.csv"
    caminho.write_bytes(t8.raw)
    fonte = open_review_csv(caminho)
    t8.decision_rows = [to_decision_row(linha) for lote in iter_batches(fonte) for linha in lote]
    _aplica(run, t8, clock)


# ---------- Então ----------


@then(parsers.re(r"^a primeira linha do CSV é o cabeçalho da fila de revisão da spec$"))
def cabecalho_da_fila(t8: Any) -> None:
    cabecalho, _ = _http.parse_csv(_resposta(t8))
    assert tuple(cabecalho) == CABECALHO_FILA


@then(parsers.re(r"^a linha tem (?P<pares>" + _PARES + r")$"))
def linha_tem_campos(t8: Any, pares: str) -> None:
    linha = _primeira_linha(t8)
    for campo, valor in _PAR.findall(pares):
        assert linha.get(campo) == valor, f"campo {campo} diferente do esperado"


@then(parsers.re(r'^a linha tem "company_domain_id" igual ao id do vínculo$'))
def linha_tem_id_do_vinculo(t8: Any) -> None:
    assert _primeira_linha(t8)["company_domain_id"] == str(_id_vinculo_revisao(t8))


@then(parsers.re(r'^as células (?P<colunas>"[^"]*"(?: e "[^"]*")*) estão vazias$'))
def celulas_vazias(t8: Any, colunas: str) -> None:
    linha = _primeira_linha(t8)
    for campo in _ASPAS.findall(colunas):
        assert linha[campo] == "", f"a célula {campo} deveria estar vazia"


@then(parsers.re(r'^o resultado da linha é "(?P<resultado>[^"]*)"$'))
def resultado_da_linha(t8: Any, resultado: str) -> None:
    assert _resultados(t8)[0].result == resultado


@then(parsers.re(r'^a primeira linha é rejeitada com motivo "(?P<motivo>[^"]*)"$'))
def primeira_linha_rejeitada(t8: Any, motivo: str) -> None:
    saida = _resultados(t8)[0]
    assert saida.result == "rejected"
    assert saida.reason == motivo


@then(parsers.re(r"^a segunda linha é aplicada$"))
def segunda_linha_aplicada(t8: Any) -> None:
    assert _resultados(t8)[1].result == "applied"


@then(parsers.re(r'^a linha é rejeitada com motivo "(?P<motivo>[^"]*)"$'))
def linha_rejeitada_com_motivo(t8: Any, motivo: str) -> None:
    saida = _resultados(t8)[0]
    assert saida.result == "rejected"
    assert saida.reason == motivo


@then(parsers.re(r'^as duas linhas são rejeitadas com motivo "(?P<motivo>[^"]*)"$'))
def duas_linhas_rejeitadas(t8: Any, motivo: str) -> None:
    saidas = _resultados(t8)
    assert len(saidas) == 2
    for saida in saidas:
        assert saida.result == "rejected"
        assert saida.reason == motivo


@then(parsers.re(r"^o motivo de rejeição não contém dados da linha$"))
def motivo_sem_dados_da_linha(t8: Any) -> None:
    for saida in _resultados(t8):
        if saida.result == "rejected":
            assert saida.reason is not None
            assert re.fullmatch(_MOTIVO_REJEICAO, saida.reason), "motivo com dados da linha"


@then(
    parsers.re(
        r'^o vínculo de "(?P<nome>[^"]*)" com "(?P<fqdn>[^"]*)"'
        r" (?:fica|continua) (?P<status>[A-Z_]+)$"
    )
)
def vinculo_com_status(run: Callable[..., Any], t8: Any, nome: str, fqdn: str, status: str) -> None:
    assert _vinculo(run, t8, nome, fqdn).status == status


@then(parsers.re(r"^o vínculo tem (?P<pares>" + _PARES + r")$"))
def vinculo_tem_campos(run: Callable[..., Any], t8: Any, pares: str) -> None:
    link = _vinculo_revisao(run, t8)
    for campo, valor in _PAR.findall(pares):
        atual = getattr(link, campo)
        assert ("" if atual is None else str(atual)) == valor, f"campo {campo} diferente"


@then(parsers.re(r'^os motivos do vínculo incluem "(?P<motivo>[^"]*)"$'))
def motivos_do_vinculo_incluem(run: Callable[..., Any], t8: Any, motivo: str) -> None:
    assert motivo in _vinculo_revisao(run, t8).reasons


@then(parsers.re(r'^a empresa "(?P<nome>[^"]*)" fica com estado de domínio (?P<estado>[A-Z_]+)$'))
def empresa_fica_com_estado(run: Callable[..., Any], t8: Any, nome: str, estado: str) -> None:
    assert _empresa(run, t8, nome).domain_state == estado


@then(parsers.re(r"^a data de decisão do vínculo não mudou$"))
def data_de_decisao_nao_mudou(run: Callable[..., Any], t8: Any) -> None:
    assert _vinculo_revisao(run, t8).checked_at == t8.snapshot


@then(parsers.re(r"^nenhum item de job foi criado$"))
def nenhum_item_de_job_criado(run: Callable[..., Any], t8: Any) -> None:
    assert contar(run, t8.session_factory, JobItemRow) == 0
