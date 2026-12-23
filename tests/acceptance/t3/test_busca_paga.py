"""Steps de `busca_paga.feature` (plano T3-11; spec 03 R4, R25, R31–R37, R39).

Steps comuns (empresa, job, `Quando` de etapa, `Então` de vínculo e de etapa) vêm do
`conftest.py` da T3. Aqui ficam só os `Então` exclusivos da busca paga.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from pytest_bdd import parsers, scenarios, then
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.usage import Charge
from app.domain.constants import OPERATION_SEARCH
from app.domain.enums import DomainLinkStatus
from app.repositories import companies as companies_repo
from app.repositories.models import CompanyDomainRow, CompanyRow
from tests.acceptance.t3.conftest import T3World
from tests.conftest import Fakes
from tests.fixtures.t3.banco import all_text, evidence_of_link

scenarios("t3/busca_paga.feature")

PROVEDOR_DE_BUSCA = "brave"


def _cobrancas_de_busca(fakes: Fakes) -> list[Charge]:
    return [
        charge
        for charge in fakes.budget.charges
        if (charge.provider, charge.operation) == (PROVEDOR_DE_BUSCA, OPERATION_SEARCH)
    ]


async def _empresa_relida(session: AsyncSession, company_id: Any) -> CompanyRow:
    await session.flush()
    session.expire_all()
    row = await companies_repo.get_company(session, company_id)
    assert row is not None, "empresa sumiu do banco"
    return row


async def _confirmados_da_empresa(session: AsyncSession, company_id: Any) -> list[CompanyDomainRow]:
    await session.flush()
    session.expire_all()
    stmt = select(CompanyDomainRow).where(
        CompanyDomainRow.company_id == company_id,
        CompanyDomainRow.status == DomainLinkStatus.CONFIRMED,
    )
    return list((await session.execute(stmt)).scalars().all())


# ---------------------------------------------------------------- Então


@then("a reserva de orçamento do provedor de busca aconteceu antes da chamada de busca")
def _entao_reserva_antes_da_busca(t3: T3World) -> None:
    assert t3.search.charge_at_call, "a busca não foi chamada"
    charge = t3.search.charge_at_call[0]
    assert charge is not None, "a busca foi chamada sem reserva de orçamento ativa"
    assert charge.provider == PROVEDOR_DE_BUSCA
    assert charge.operation == OPERATION_SEARCH


@then("o uso do provedor de busca foi registrado com 1 unidade")
def _entao_uso_da_busca_registrado(fakes: Fakes) -> None:
    cobrancas = _cobrancas_de_busca(fakes)
    assert cobrancas, "nenhuma cobrança de busca foi feita"
    ultima = cobrancas[-1]
    assert ultima.settled, "a cobrança de busca não foi liquidada"
    assert ultima.actual_units == 1, f"unidades reais: {ultima.actual_units}"


@then(parsers.re(r"^a data da última busca da empresa (?P<sinal>foi|não foi) registrada$"))
def _entao_data_da_busca(
    sinal: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    row = run(_empresa_relida(db_session, t3.main_id()))
    if sinal == "foi":
        assert row.last_search_at is not None, "last_search_at não foi registrado"
    else:
        assert row.last_search_at is None, f"last_search_at = {row.last_search_at}"


@then(parsers.re(r'^nenhuma tabela contém o texto "(?P<texto>[^"]*)"$'))
def _entao_nenhuma_tabela_contem(
    texto: str, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    assert texto not in run(all_text(db_session)), "o texto apareceu no banco"


@then(parsers.re(r'^toda evidência do vínculo tem URL de origem em "(?P<dominio>[^"]*)"$'))
def _entao_evidencia_com_origem(
    dominio: str, t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    link = t3.last_link
    if link is None:
        confirmados = run(_confirmados_da_empresa(db_session, t3.main_id()))
        assert len(confirmados) == 1, f"{len(confirmados)} vínculos CONFIRMED na empresa"
        link = confirmados[0]
    evidencias = run(evidence_of_link(db_session, link.id))
    assert evidencias, "o vínculo não tem evidência"
    for evidencia in evidencias:
        host = urlsplit(evidencia.source_url).hostname or ""
        assert host.removeprefix("www.") == dominio, f"origem da evidência: {host}"


@then(parsers.re(r'^a consulta enviada à busca foi "(?P<consulta>[^"]*)"$'))
def _entao_consulta_enviada(consulta: str, fakes: Fakes) -> None:
    assert fakes.search.calls, "a busca não foi chamada"
    assert fakes.search.calls[0][0] == consulta


@then("a reserva de orçamento foi liberada sem custo")
def _entao_reserva_liberada(fakes: Fakes) -> None:
    cobrancas = _cobrancas_de_busca(fakes)
    assert cobrancas, "nenhuma cobrança de busca foi feita"
    ultima = cobrancas[-1]
    assert ultima.settled, "a cobrança de busca não foi liquidada"
    assert ultima.actual_cost_usd == Decimal(0), f"custo real: {ultima.actual_cost_usd}"
    assert fakes.budget.spent_usd == Decimal(0), f"gasto: {fakes.budget.spent_usd}"
