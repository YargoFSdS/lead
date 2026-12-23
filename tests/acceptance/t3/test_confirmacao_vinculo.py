"""Steps de `confirmacao_vinculo.feature` e `confirmacao_vinculo_auditoria.feature` (plano T3-10).

Os `Dado`, `Quando` e `Então` comuns (empresa, candidato, site, log, `fica`/`não fica`, motivos)
vêm do arnês `tests/acceptance/t3/conftest.py`. Aqui ficam só os que faltam para esta trilha.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from pytest_bdd import parsers, scenarios, then
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.normalize import normalize_fqdn
from app.repositories import companies as companies_repo
from app.repositories.models import CompanyDomainRow, CompanyRow, DomainRow
from app.services.domain_discovery.constants import RULE_VERSION
from tests.acceptance.t3.conftest import T3World, _vinculo_relido
from tests.conftest import Fakes
from tests.fixtures.t3.banco import domain_row, evidence_of_link, links_of, pick_link

scenarios("t3/confirmacao_vinculo.feature")
scenarios("t3/confirmacao_vinculo_auditoria.feature")


# ---------------------------------------------------------------- consultas locais


async def _vinculos_do_dominio(session: AsyncSession, fqdn: str) -> list[CompanyDomainRow]:
    """Vínculos com o FQDN em todas as empresas do cenário."""
    await session.flush()
    session.expire_all()
    stmt = (
        select(CompanyDomainRow)
        .join(DomainRow, DomainRow.id == CompanyDomainRow.domain_id)
        .where(DomainRow.fqdn == fqdn)
        .order_by(CompanyDomainRow.created_at)
    )
    return list((await session.execute(stmt)).scalars().all())


async def _empresas_com_vinculo(session: AsyncSession, domain_id: uuid.UUID) -> list[CompanyRow]:
    await session.flush()
    session.expire_all()
    ids = set(
        (
            await session.execute(
                select(CompanyDomainRow.company_id).where(CompanyDomainRow.domain_id == domain_id)
            )
        )
        .scalars()
        .all()
    )
    empresas: list[CompanyRow] = []
    for company_id in ids:
        row = await companies_repo.get_company(session, company_id)
        assert row is not None, "empresa sumiu do banco"
        empresas.append(row)
    return empresas


def _fqdn_de(raw: str) -> str:
    fqdn = normalize_fqdn(raw)
    assert fqdn is not None, f"domínio inválido no cenário: {raw}"
    return fqdn


def _ultimo_vinculo_verificado(t3: T3World) -> CompanyDomainRow:
    assert t3.last_link is not None, "nenhum vínculo foi verificado antes deste Então"
    return t3.last_link


async def _evidencias_do_ultimo(t3: T3World, session: AsyncSession) -> list[tuple[str, str, str]]:
    """Tipo, URL de origem e trecho de cada evidência do último vínculo verificado."""
    assert t3.last_link is not None, "nenhum vínculo foi verificado antes deste Então"
    link = await _vinculo_relido(session, _ultimo_vinculo_verificado(t3))
    evidencias = await evidence_of_link(session, link.id)
    return [(e.kind.value, e.source_url, e.excerpt) for e in evidencias]


# ---------------------------------------------------------------- Então


@then(
    parsers.re(
        r"^o vínculo tem evidência do tipo (?P<kind>[A-Z_]+) "
        r'com URL de origem terminada em "(?P<fim>[^"]*)"$'
    )
)
def _entao_evidencia_do_tipo(
    kind: str, fim: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    evidencias = run(_evidencias_do_ultimo(t3, db_session))
    assert any(k == kind and url.endswith(fim) for k, url, _ in evidencias), (
        f"nenhuma evidência {kind} com URL terminada em {fim}"
    )


@then(parsers.re(r'^no máximo (?P<n>\d+) páginas de "(?P<fqdn>[^"]*)" foram buscadas$'))
def _entao_no_maximo_paginas(n: str, fqdn: str, fakes: Fakes) -> None:
    dominio = _fqdn_de(fqdn)
    hosts = [urlsplit(url).hostname for url in fakes.fetcher.calls]
    buscadas = [h for h in hosts if h in (dominio, f"www.{dominio}")]
    assert len(buscadas) <= int(n), f"{len(buscadas)} páginas de {dominio} buscadas, máximo {n}"


@then(
    parsers.re(
        r'^o domínio "(?P<fqdn>[^"]*)" (?P<situacao>fica|não fica) marcado como compartilhado$'
    )
)
def _entao_dominio_compartilhado(
    fqdn: str, situacao: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    row = run(domain_row(db_session, _fqdn_de(fqdn)))
    assert row is not None, f"domínio {fqdn} não existe"
    esperado = situacao == "fica"
    assert row.is_shared is esperado, f"is_shared de {fqdn} é {row.is_shared}, esperado {esperado}"


@then(parsers.re(r'^o domínio "(?P<fqdn>[^"]*)" fica marcado como dependente de JavaScript$'))
def _entao_dominio_precisa_js(fqdn: str, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    row = run(domain_row(db_session, _fqdn_de(fqdn)))
    assert row is not None, f"domínio {fqdn} não existe"
    assert row.needs_js is True, f"{fqdn} não está marcado como dependente de JavaScript"


@then(parsers.re(r'^os (?P<n>\d+) vínculos com "(?P<fqdn>[^"]*)" ficam (?P<status>[A-Z_]+)$'))
def _entao_n_vinculos_ficam(
    n: str, fqdn: str, status: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    links = run(_vinculos_do_dominio(db_session, _fqdn_de(fqdn)))
    assert len(links) == int(n), f"{len(links)} vínculos com {fqdn}, esperado {n}"
    diferentes = [link.status for link in links if link.status.value != status]
    assert not diferentes, f"vínculos com {fqdn} em {diferentes}, esperado {status}"
    t3.last_link = pick_link(links)


@then(parsers.re(r"^as (?P<n>\d+) empresas ficam com estado de domínio (?P<estado>[A-Z_]+)$"))
def _entao_n_empresas_estado(
    n: str, estado: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    link = run(_vinculo_relido(db_session, _ultimo_vinculo_verificado(t3)))
    empresas = run(_empresas_com_vinculo(db_session, link.domain_id))
    assert len(empresas) == int(n), f"{len(empresas)} empresas com o domínio, esperado {n}"
    divergentes = [e.domain_state.value for e in empresas if e.domain_state.value != estado]
    assert not divergentes, f"estados de domínio {divergentes}, esperado {estado}"


@then(parsers.re(r'^o vínculo com "(?P<fqdn>[^"]*)" não tem decisão registrada$'))
def _entao_vinculo_sem_decisao(
    fqdn: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    empresa = t3.candidate_company_id or t3.main_id()
    link = pick_link(run(links_of(db_session, empresa, _fqdn_de(fqdn))))
    assert link is not None, f"nenhum vínculo com {fqdn}"
    assert link.decided_by is None, f"vínculo com {fqdn} tem decided_by {link.decided_by}"
    assert link.checked_at is None, f"vínculo com {fqdn} tem checked_at"
    assert link.reasons == [], f"vínculo com {fqdn} tem motivos {link.reasons}"
    t3.last_link = link


@then(parsers.re(r"^o vínculo registra a versão da regra vigente$"))
def _entao_versao_da_regra(t3: T3World, db_session: AsyncSession, run: Callable[..., Any]) -> None:
    link = run(_vinculo_relido(db_session, _ultimo_vinculo_verificado(t3)))
    assert link.rule_version == RULE_VERSION, (
        f"versão da regra {link.rule_version}, esperada {RULE_VERSION}"
    )


@then(parsers.re(r'^nenhum trecho de evidência contém "(?P<valor>[^"]*)"$'))
def _entao_trecho_sem_valor(
    valor: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    evidencias = run(_evidencias_do_ultimo(t3, db_session))
    assert evidencias, "o vínculo não tem evidências para conferir"
    assert not any(valor in trecho for _, _, trecho in evidencias), f"trecho contém {valor!r}"


@then(parsers.re(r"^nenhum trecho de evidência tem mais de (?P<n>\d+) caracteres$"))
def _entao_trecho_curto(
    n: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    evidencias = run(_evidencias_do_ultimo(t3, db_session))
    assert evidencias, "o vínculo não tem evidências para conferir"
    longos = [len(trecho) for _, _, trecho in evidencias if len(trecho) > int(n)]
    assert not longos, f"trechos com {longos} caracteres, máximo {n}"
