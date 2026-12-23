"""Steps de `ordem_resolucao.feature` e `ordem_resolucao_auditoria.feature` (plano T3-08).

Os `Dado`, `Quando` e `Então` comuns ficam em `conftest.py` da trilha. Aqui entram só os
`Então` desta rodada: DNS, vínculos GROUP, contagem de vínculos e evidências, homes lidas e
vínculos rejeitados. Consultas só leem (`select` sobre os modelos ORM).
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
from app.domain.enums import DomainLinkStatus, DomainSource, EvidenceKind
from app.providers.fakes import FakeDnsResolver
from app.repositories.models import CompanyDomainRow
from tests.conftest import Fakes
from tests.fixtures.t3.banco import evidence_of_link, links_of

scenarios("t3/ordem_resolucao.feature")
scenarios("t3/ordem_resolucao_auditoria.feature")

Run = Callable[..., Any]


def _fqdn(raw: str) -> str:
    fqdn = normalize_fqdn(raw)
    assert fqdn is not None, f"domínio inválido no cenário: {raw}"
    return fqdn


async def _vinculos_da_empresa(
    session: AsyncSession,
    company_id: uuid.UUID,
    *,
    status: DomainLinkStatus | None = None,
    source: DomainSource | None = None,
) -> list[CompanyDomainRow]:
    await session.flush()
    session.expire_all()
    stmt = select(CompanyDomainRow).where(CompanyDomainRow.company_id == company_id)
    if status is not None:
        stmt = stmt.where(CompanyDomainRow.status == status)
    if source is not None:
        stmt = stmt.where(CompanyDomainRow.source == source)
    return list((await session.execute(stmt)).scalars().all())


@then(parsers.re(r"^nenhum candidato de origem HEURISTIC foi consultado no DNS$"))
def _entao_nenhum_heuristico_consultado(fakes: Fakes) -> None:
    dns: FakeDnsResolver = fakes.dns
    assert dns.host_calls == [], f"{len(dns.host_calls)} consulta(s) de DNS feita(s)"


@then(
    parsers.re(
        r'^nenhum vínculo de origem GROUP é criado para a empresa de CNPJ "(?P<cnpj>[^"]*)"$'
    )
)
def _entao_nenhum_vinculo_group(cnpj: str, t3: Any, db_session: AsyncSession, run: Run) -> None:
    grupo = run(_vinculos_da_empresa(db_session, t3.company_id_of(cnpj), source=DomainSource.GROUP))
    assert not grupo, f"{len(grupo)} vínculo(s) GROUP criado(s)"


@then(parsers.re(r'^existe exatamente (?P<n>\d+) vínculos? da empresa com "(?P<fqdn>[^"]*)"$'))
def _entao_existe_n_vinculos(
    n: str, fqdn: str, t3: Any, db_session: AsyncSession, run: Run
) -> None:
    links = run(links_of(db_session, t3.main_id(), _fqdn(fqdn)))
    assert len(links) == int(n), f"{len(links)} vínculo(s) com {fqdn}, esperado {n}"
    t3.last_link = links[0] if links else None


@then(
    parsers.re(
        r"^existe exatamente (?P<n>\d+) evidências? do tipo (?P<tipo>[A-Z_]+) para esse vínculo$"
    )
)
def _entao_existe_n_evidencias(
    n: str, tipo: str, t3: Any, db_session: AsyncSession, run: Run
) -> None:
    assert t3.last_link is not None, "nenhum vínculo guardado no cenário"
    link_id = t3.last_link.id
    evidencias = run(evidence_of_link(db_session, link_id))
    do_tipo = [item for item in evidencias if item.kind == EvidenceKind(tipo)]
    assert len(do_tipo) == int(n), (
        f"{len(do_tipo)} evidência(s) do tipo {tipo} no vínculo, esperado {n}"
    )


@then(parsers.re(r'^a home de "(?P<fqdn>[^"]*)" foi buscada exatamente (?P<n>\d+) vez(?:es)?$'))
def _entao_home_buscada(fqdn: str, n: str, fakes: Fakes) -> None:
    dominio = _fqdn(fqdn)
    hosts = {dominio, f"www.{dominio}"}
    homes = [
        url
        for url in fakes.fetcher.calls
        if (partes := urlsplit(url)).hostname in hosts and partes.path in ("", "/")
    ]
    assert len(homes) == int(n), f"home de {dominio} buscada {len(homes)} vez(es), esperado {n}"


@then(parsers.re(r"^exatamente (?P<n>\d+) vínculos da empresa ficam REJECTED$"))
def _entao_n_vinculos_rejeitados(n: str, t3: Any, db_session: AsyncSession, run: Run) -> None:
    rejeitados = run(
        _vinculos_da_empresa(db_session, t3.main_id(), status=DomainLinkStatus.REJECTED)
    )
    assert len(rejeitados) == int(n), f"{len(rejeitados)} vínculo(s) REJECTED, esperado {n}"
