"""Steps da trilha `matcher_llm` (plano T3-12): reserva, chamadas, uso registrado e texto enviado.

Os `Dado`/`Quando` comuns e os `Então` de vínculo, etapa e orçamento estão em `conftest.py`.
Aqui ficam só os steps específicos do LLM (R14, R26, R36, R40–R50).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from typing import Any

from pytest_bdd import parsers, scenarios, then
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.usage import Charge
from app.domain.constants import OPERATION_MATCH
from app.repositories.models import CompanyDomainRow
from tests.acceptance.t3.conftest import T3World
from tests.conftest import Fakes
from tests.fixtures.t3.banco import evidence_of_link

scenarios("t3/matcher_llm.feature")

PROVEDOR_LLM = "openai"
CHAVES_DE_USO_LLM = frozenset({"model", "prompt_version", "input_tokens", "output_tokens"})
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _cobrancas_do_llm(fakes: Fakes) -> list[Charge]:
    return [charge for charge in fakes.budget.charges if charge.provider == PROVEDOR_LLM]


def _cobranca_llm_registrada(fakes: Fakes) -> Charge:
    cobrancas = _cobrancas_do_llm(fakes)
    assert cobrancas, "nenhuma cobrança do LLM foi aberta"
    charge = cobrancas[-1]
    assert charge.settled, "a cobrança do LLM não foi liquidada"
    assert charge.reported, "o uso do LLM não foi informado à cobrança"
    return charge


def _texto_enviado_ao_llm(t3: T3World) -> str:
    assert t3.replay is not None, "o LLM não foi configurado no cenário"
    assert t3.replay.calls, "o LLM não recebeu nenhuma chamada"
    ultima = t3.replay.calls[-1]
    return f"{ultima['system']}\n{ultima['user']}"


async def _ids_internos_do_cenario(session: AsyncSession, company_id: uuid.UUID) -> set[str]:
    """Identificadores do banco ligados à empresa: empresa, vínculos e domínios."""
    await session.flush()
    stmt = select(CompanyDomainRow.id, CompanyDomainRow.domain_id).where(
        CompanyDomainRow.company_id == company_id
    )
    ids: set[str] = {str(company_id)}
    for link_id, domain_id in (await session.execute(stmt)).all():
        ids.add(str(link_id))
        ids.add(str(domain_id))
    return ids


# ---------------------------------------------------------------- Então: orçamento e chamadas


@then(parsers.re(r"^a reserva de orçamento do LLM aconteceu antes da chamada ao LLM$"))
def _entao_reserva_antes_da_chamada(t3: T3World, fakes: Fakes) -> None:
    assert t3.matcher.charge_at_call, "o LLM não foi chamado"
    charge = t3.matcher.charge_at_call[0]
    assert charge is not None, "a chamada ao LLM ocorreu fora de uma reserva de orçamento"
    assert charge.provider == PROVEDOR_LLM
    assert charge.operation == OPERATION_MATCH
    assert any(charge is reservada for reservada in fakes.budget.charges), (
        "a reserva do LLM não está registrada no orçamento"
    )


@then(parsers.re(r"^exatamente (?P<n>\d+) chamadas? ao LLM (?:foi|foram) feitas?$"))
def _entao_n_chamadas_ao_llm(n: str, t3: T3World) -> None:
    esperado = int(n)
    assert len(t3.matcher.calls) == esperado, f"{len(t3.matcher.calls)} chamada(s) ao LLM"
    if t3.replay is not None:
        assert len(t3.replay.calls) == esperado, f"{len(t3.replay.calls)} envio(s) ao LLM"


@then(parsers.re(r"^nenhuma chamada ao LLM foi feita$"))
def _entao_nenhuma_chamada_ao_llm(t3: T3World) -> None:
    assert t3.matcher.calls == [], f"{len(t3.matcher.calls)} chamada(s) ao LLM"
    if t3.replay is not None:
        assert t3.replay.calls == [], f"{len(t3.replay.calls)} envio(s) ao LLM"


# ---------------------------------------------------------------- Então: uso registrado


@then(parsers.re(r"^o uso do LLM foi registrado$"))
def _entao_uso_llm_registrado(fakes: Fakes) -> None:
    _cobranca_llm_registrada(fakes)


@then(
    parsers.re(
        r"^o uso do LLM foi registrado com provedor, modelo, versão do prompt "
        r"e tokens de entrada e saída$"
    )
)
def _entao_uso_llm_com_detalhes(fakes: Fakes) -> None:
    charge = _cobranca_llm_registrada(fakes)
    assert charge.provider == PROVEDOR_LLM
    assert set(charge.metadata) == CHAVES_DE_USO_LLM, (
        f"chaves de uso do LLM: {sorted(charge.metadata)}"
    )


@then(parsers.re(r"^o registro de uso do LLM não contém trecho de evidência nem nome da empresa$"))
def _entao_registro_sem_trecho_nem_nome(
    t3: T3World,
    fakes: Fakes,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    charge = _cobranca_llm_registrada(fakes)
    texto = " ".join(str(valor) for valor in charge.metadata.values())
    assert "empresa exemplo" not in texto.lower(), "nome da empresa no registro de uso"
    links = run(_ids_de_vinculos(db_session, t3))
    for link_id in links:
        for evidence in run(evidence_of_link(db_session, link_id)):
            trecho = evidence.excerpt
            assert not trecho or trecho not in texto, "trecho de evidência no registro de uso"


async def _ids_de_vinculos(session: AsyncSession, t3: T3World) -> list[uuid.UUID]:
    await session.flush()
    stmt = select(CompanyDomainRow.id).where(CompanyDomainRow.company_id == t3.main_id())
    return list((await session.execute(stmt)).scalars().all())


# ---------------------------------------------------------------- Então: texto enviado ao LLM


@then(parsers.re(r'^o texto enviado ao LLM (?P<neg>não )?contém "(?P<valor>[^"]*)"$'))
def _entao_texto_enviado_contem(neg: str | None, valor: str, t3: T3World) -> None:
    texto = _texto_enviado_ao_llm(t3)
    if neg:
        assert valor.lower() not in texto.lower(), f"o texto enviado ao LLM contém {valor!r}"
    else:
        assert valor in texto, f"o texto enviado ao LLM não contém {valor!r}"


@then(parsers.re(r"^o texto enviado ao LLM não contém identificadores internos do banco$"))
def _entao_texto_sem_ids_internos(
    t3: T3World, db_session: AsyncSession, run: Callable[..., Any]
) -> None:
    texto = _texto_enviado_ao_llm(t3)
    achado = _UUID.search(texto)
    assert achado is None, "UUID no texto enviado ao LLM"
    for identificador in run(_ids_internos_do_cenario(db_session, t3.main_id())):
        assert identificador not in texto, "identificador interno no texto enviado ao LLM"
    for company_id in t3.companies.values():
        assert str(company_id) not in texto, "identificador interno no texto enviado ao LLM"
