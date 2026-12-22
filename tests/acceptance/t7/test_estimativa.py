"""Cenários de `estimativa.feature` (T7-09): contagem por etapa e custo estimado (R17, R18).

A estimativa é só leitura. Os provedores do cenário saem de `Settings` construídas por extenso
(`model_copy` não valida). Steps comuns (`nenhuma chamada paga foi registrada`,
`nenhuma reserva de orçamento foi feita`) vêm de `conftest.py`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.hashing import value_hash
from app.core.settings import Settings
from app.core.tariffs import load_tariffs
from app.domain.constants import PROVIDER_LOCAL
from app.domain.enums import (
    CompanyDomainState,
    ContactOrigin,
    ContactType,
    Eligibility,
    EmailCheckStatus,
    Step,
)
from app.domain.models import JobEstimate, JobOptions
from app.repositories import companies, contacts, domains
from app.repositories.models import CompanyRow, ContactCheckRow, ContactRow, JobItemRow
from app.repositories.types import ContactCheckUpsert, ContactUpsert
from app.worker.estimate import estimate_job
from tests.acceptance.conftest import TEST_PEPPER, ScenarioState
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._worker import T7State
from tests.conftest import TEST_DATABASE_URL
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7 import lotes

scenarios("t7/estimativa.feature")

TARIFFS_SEM_BRAVE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "t7" / "tariffs_sem_brave.toml"
)
DOMINIO_CATCH_ALL = "catchall-t7.example"
VALIDADE = timedelta(days=30)
ROTULOS_CUSTO = {
    "de busca": "search",
    "de IA": "llm",
    "de verificação de e-mail": "email_verification",
    "total": "total",
}
GrupoLote = tuple[int, Eligibility, CompanyDomainState]


# ---------------------------------------------------------------------------------------------
# ajudantes


def _configuracoes_pagas() -> Settings:
    """Mesmos valores da fixture `settings`, com os três provedores pagos do cenário."""
    return Settings(
        _env_file=None,
        app_env="test",
        database_url=TEST_DATABASE_URL,
        api_key="test-api-key",
        suppression_pepper="test-pepper",
        crawler_user_agent="LeadIntelligenceBR-Test/0.1",
        allow_paid_providers=True,
        search_provider="brave",
        brave_api_key="x",
        llm_provider="openai",
        openai_api_key="x",
        llm_model="modelo-teste",
        email_verifier_provider="millionverifier",
        millionverifier_api_key="x",
    )


def _cria_lote_por_grupos(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
    grupos: list[GrupoLote],
) -> None:
    """Importação com as empresas dos grupos `(quantidade, elegibilidade, estado de domínio)`."""
    total = sum(n for n, _, _ in grupos)
    now = t7.deps.clock.now()

    async def _go() -> tuple[UUID, list[tuple[UUID, str]]]:
        async with fabrica() as s:
            import_id, empresas = await lotes.cria_lote(s, cnpj_factory, total, now=now)
            inicio = 0
            for n, elegibilidade, estado in grupos:
                for company_id, _ in empresas[inicio : inicio + n]:
                    await companies.set_eligibility(s, company_id, elegibilidade, now=now)
                    await companies.set_domain_state(s, company_id, estado, now=now, force=True)
                inicio += n
            await s.commit()
        return import_id, empresas

    ctx.import_id, empresas = run(_go())
    elegiveis: list[UUID] = []
    inicio = 0
    for n, elegibilidade, _ in grupos:
        if elegibilidade is Eligibility.ELIGIBLE:
            elegiveis.extend(cid for cid, _ in empresas[inicio : inicio + n])
        inicio += n
    t7.extra["lote"] = empresas
    t7.extra["elegiveis"] = elegiveis


async def _grava_email(
    s: AsyncSession,
    now: datetime,
    valor: str,
    dono: UUID,
    status: EmailCheckStatus,
    provedor: str,
    metadados: dict[str, str],
    validade: datetime | None,
) -> None:
    """Contato da empresa e a verificação do valor (mesma chave de hash do contato)."""
    await contacts.upsert_contact(
        s,
        ContactUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            origin=ContactOrigin.IMPORT,
            company_id=dono,
        ),
        pepper=TEST_PEPPER,
        now=now,
    )
    await contacts.upsert_contact_check(
        s,
        ContactCheckUpsert(
            type=ContactType.EMAIL,
            normalized_value=valor,
            status=status,
            provider=provedor,
            expires_at=validade,
            metadata_minimized=dict(metadados),
        ),
        pepper=TEST_PEPPER,
        now=now,
    )


def _interpreta(pedido: str) -> tuple[JobOptions, int | None]:
    """Traduz o trecho de `a estimativa é pedida …` em opções do job e `max_companies`."""
    texto = pedido.removesuffix(" para esse lote")
    maximo: int | None = None
    achado = re.search(r" e max_companies igual a (\d+)$", texto)
    if achado is not None:
        maximo = int(achado.group(1))
        texto = texto[: achado.start()]
    if texto == "sem nenhuma opção paga":
        return JobOptions(), maximo
    if texto == "com busca, IA e verificação de e-mail habilitadas":
        return (
            JobOptions(search_enabled=True, llm_enabled=True, email_verification_enabled=True),
            maximo,
        )
    if texto == "apenas com verificação de e-mail habilitada":
        return JobOptions(email_verification_enabled=True), maximo
    if texto == "com busca habilitada":
        return JobOptions(search_enabled=True), maximo
    raise AssertionError(f"pedido de estimativa não reconhecido: {pedido!r}")


def _estimativa(t7: T7State) -> JobEstimate:
    estimativa = t7.extra.get("estimativa")
    assert isinstance(estimativa, JobEstimate), (
        f"não há estimativa; erro: {type(t7.error).__name__ if t7.error else 'nenhum'}"
    )
    return estimativa


def _entra_na_busca(elegibilidade: Eligibility, estado: CompanyDomainState) -> bool:
    """Empresa que conta como busca paga (S de R17): sem passada gratuita ou esgotada."""
    if elegibilidade is Eligibility.PENDING:
        return True
    return elegibilidade is Eligibility.ELIGIBLE and estado in (
        CompanyDomainState.FREE_EXHAUSTED,
        CompanyDomainState.PENDING,
    )


async def _empresas_do_import(fabrica: Any, import_id: UUID) -> list[Any]:
    async with fabrica() as s:
        result = await s.execute(
            select(
                CompanyRow.cnpj_root,
                CompanyRow.is_head,
                CompanyRow.cnpj,
                CompanyRow.eligibility,
                CompanyRow.domain_state,
            ).where(CompanyRow.import_id == import_id)
        )
        return list(result.all())


async def _conta(fabrica: Any, modelo: Any) -> int:
    async with fabrica() as s:
        return int(await s.scalar(select(func.count()).select_from(modelo)) or 0)


# ---------------------------------------------------------------------------------------------
# Dado (contexto)


@given("as tarifas vigentes:")
def _dado_tarifas(datatable: list[list[str]], t7: T7State) -> None:
    cabecalho, *linhas = datatable
    assert cabecalho == ["provedor", "operação", "custo por unidade"]
    hoje = t7.deps.clock.now().date()
    for provedor, operacao, custo in linhas:
        assert t7.deps.tariffs.unit_cost(provedor, operacao, hoje) == Decimal(custo)


@given(
    parsers.re(
        r'^os provedores configurados "(?P<busca>[^"]*)" para busca, '
        r'"(?P<ia>[^"]*)" para IA e "(?P<verificacao>[^"]*)" para verificação de e-mail$'
    )
)
def _dado_provedores(busca: str, ia: str, verificacao: str, t7: T7State) -> None:
    assert (busca, ia, verificacao) == ("brave", "openai", "millionverifier")
    t7.deps = replace(t7.deps, settings=_configuracoes_pagas())


@given("um lote importado com:")
def _dado_lote_por_tabela(
    datatable: list[list[str]],
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    cabecalho, *linhas = datatable
    assert cabecalho == ["empresas", "elegibilidade", "estado de domínio"]
    grupos: list[GrupoLote] = [
        (int(n), Eligibility(elegibilidade), CompanyDomainState(estado))
        for n, elegibilidade, estado in linhas
    ]
    _cria_lote_por_grupos(t7, ctx, fabrica, cnpj_factory, run, grupos)


@given(
    parsers.re(
        r"^um lote importado com (?P<n>\d+) empresas de elegibilidade PENDING "
        r"e estado de domínio PENDING$"
    )
)
def _dado_lote_pendente(
    n: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    grupos: list[GrupoLote] = [(int(n), Eligibility.PENDING, CompanyDomainState.PENDING)]
    _cria_lote_por_grupos(t7, ctx, fabrica, cnpj_factory, run, grupos)


@given(
    parsers.re(
        r"^(?P<n>\d+) e-mails distintos aprovados na fase gratuita, "
        r"pertencentes às empresas elegíveis do lote$"
    )
)
def _dado_emails_da_fase_gratuita(
    n: str, t7: T7State, fabrica: Any, run: Callable[..., Any]
) -> None:
    elegiveis: list[UUID] = t7.extra["elegiveis"]
    emails: list[dict[str, Any]] = [
        {
            "valor": f"contato{i}@empresa{i}.example",
            "dono": elegiveis[(i - 1) % len(elegiveis)],
            "verificado": False,
        }
        for i in range(1, int(n) + 1)
    ]
    t7.extra["emails"] = emails
    now = t7.deps.clock.now()

    async def _go() -> None:
        async with fabrica() as s:
            for e in emails:
                await _grava_email(
                    s,
                    now,
                    e["valor"],
                    e["dono"],
                    EmailCheckStatus.NOT_CHECKED,
                    PROVIDER_LOCAL,
                    {"stage": "free_passed"},
                    now + VALIDADE,
                )
            await s.commit()

    run(_go())


@given(
    parsers.re(r"^que (?P<n>\d+) dos e-mails já têm verificação DELIVERABLE dentro da validade$")
)
def _dado_deliverable(n: str, t7: T7State, fabrica: Any, run: Callable[..., Any]) -> None:
    alvos: list[dict[str, Any]] = t7.extra["emails"][: int(n)]
    now = t7.deps.clock.now()

    async def _go() -> None:
        async with fabrica() as s:
            for e in alvos:
                await contacts.upsert_contact_check(
                    s,
                    ContactCheckUpsert(
                        type=ContactType.EMAIL,
                        normalized_value=e["valor"],
                        status=EmailCheckStatus.DELIVERABLE,
                        provider="millionverifier",
                        expires_at=now + VALIDADE,
                    ),
                    pepper=TEST_PEPPER,
                    now=now,
                )
            await s.commit()

    run(_go())
    for e in alvos:
        e["verificado"] = True


@given(parsers.re(r"^que (?P<n>\d+) dos e-mails são de um domínio marcado como catch-all$"))
def _dado_catch_all(n: str, t7: T7State, fabrica: Any, run: Callable[..., Any]) -> None:
    alvos: list[dict[str, Any]] = [e for e in t7.extra["emails"] if not e["verificado"]][: int(n)]
    now = t7.deps.clock.now()

    async def _go() -> None:
        async with fabrica() as s:
            dominio = await domains.get_or_create_domain(s, DOMINIO_CATCH_ALL)
            await domains.set_catch_all(s, dominio.id, True)
            for e in alvos:
                antigo = e["valor"]
                novo = f"{antigo.split('@')[0]}@{DOMINIO_CATCH_ALL}"
                # regrava o valor no domínio catch-all: apaga o contato e a verificação antigos
                await s.execute(
                    delete(ContactRow).where(
                        ContactRow.company_id == e["dono"],
                        ContactRow.type == ContactType.EMAIL,
                        ContactRow.normalized_value == antigo,
                    )
                )
                await s.execute(
                    delete(ContactCheckRow).where(
                        ContactCheckRow.type == ContactType.EMAIL,
                        ContactCheckRow.value_hash == value_hash(antigo, TEST_PEPPER),
                    )
                )
                await _grava_email(
                    s,
                    now,
                    novo,
                    e["dono"],
                    EmailCheckStatus.NOT_CHECKED,
                    PROVIDER_LOCAL,
                    {"stage": "free_passed"},
                    now + VALIDADE,
                )
                e["valor"] = novo
            await s.commit()

    run(_go())


@given(
    parsers.re(
        r"^que (?P<n>\d+) dos e-mails também pertence a outras (?P<m>\d+) "
        r"empresas elegíveis do lote$"
    )
)
def _dado_email_em_outras_empresas(
    n: str, m: str, t7: T7State, fabrica: Any, run: Callable[..., Any]
) -> None:
    alvos: list[dict[str, Any]] = t7.extra["emails"][: int(n)]
    elegiveis: list[UUID] = t7.extra["elegiveis"]
    now = t7.deps.clock.now()

    async def _go() -> None:
        async with fabrica() as s:
            for e in alvos:
                outras = [c for c in elegiveis if c != e["dono"]][: int(m)]
                for company_id in outras:
                    await contacts.upsert_contact(
                        s,
                        ContactUpsert(
                            type=ContactType.EMAIL,
                            normalized_value=e["valor"],
                            origin=ContactOrigin.IMPORT,
                            company_id=company_id,
                        ),
                        pepper=TEST_PEPPER,
                        now=now,
                    )
            await s.commit()

    run(_go())


@given(parsers.re(r'^que não há tarifa vigente para "(?P<provedor>[^"]*)"/"(?P<operacao>[^"]*)"$'))
def _dado_sem_tarifa(provedor: str, operacao: str, t7: T7State) -> None:
    assert (provedor, operacao) == ("brave", "search")
    t7.deps = replace(t7.deps, tariffs=load_tariffs(TARIFFS_SEM_BRAVE))


# ---------------------------------------------------------------------------------------------
# Quando


@when(parsers.re(r"^a estimativa é pedida (?P<pedido>.+)$"))
def _quando_estimativa(
    pedido: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    opcoes, maximo = _interpreta(pedido)
    try:
        t7.extra["estimativa"] = run(
            estimate_job(
                t7.deps,
                import_id=ctx.import_id,
                max_companies=maximo,
                options=opcoes,
            )
        )
    except AppError as erro:
        t7.error = erro


# ---------------------------------------------------------------------------------------------
# Então


@then(parsers.re(r"^a estimativa informa (?P<n>\d+) empresas$"))
def _entao_empresas(n: str, t7: T7State) -> None:
    assert _estimativa(t7).companies == int(n)


@then(
    parsers.re(r"^a estimativa por etapa é DOMAIN_PAID (?P<dom>\d+) e VALIDATE_PAID (?P<val>\d+)$")
)
def _entao_por_etapa(dom: str, val: str, t7: T7State) -> None:
    por_etapa = _estimativa(t7).by_step
    assert por_etapa.get(Step.DOMAIN_PAID, 0) == int(dom)
    assert por_etapa.get(Step.VALIDATE_PAID, 0) == int(val)


@then(
    parsers.re(
        r"^o custo estimado (?P<rotulo>de busca|de IA|de verificação de e-mail|total) "
        r'é "(?P<valor>[^"]*)"$'
    )
)
def _entao_custo(rotulo: str, valor: str, t7: T7State) -> None:
    custos = _estimativa(t7).estimated_cost_usd
    assert custos[ROTULOS_CUSTO[rotulo]] == Decimal(valor)


@then(parsers.re(r"^as premissas incluem (?P<textos>.+)$"))
def _entao_premissas(textos: str, t7: T7State) -> None:
    premissas = _estimativa(t7).assumptions
    for texto in re.findall(r'"([^"]*)"', textos):
        assert texto in premissas, f"premissa ausente: {texto!r}; havia {premissas!r}"


@then(parsers.re(r'^a estimativa falha com o código "(?P<codigo>[^"]*)"$'))
def _entao_falha(codigo: str, t7: T7State) -> None:
    assert isinstance(t7.error, AppError), "a estimativa não falhou"
    assert t7.error.code == codigo


@then("a contagem de DOMAIN_PAID considera apenas as 5 primeiras empresas na ordem de raiz de CNPJ")
def _entao_contagem_das_primeiras(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    linhas = run(_empresas_do_import(fabrica, ctx.import_id))
    ordenadas = sorted(linhas, key=lambda r: (r.cnpj_root, not r.is_head, r.cnpj))
    esperado = sum(1 for r in ordenadas[:5] if _entra_na_busca(r.eligibility, r.domain_state))
    assert _estimativa(t7).by_step.get(Step.DOMAIN_PAID, 0) == esperado


@then("nenhum job foi criado")
def _entao_sem_job(t7: T7State, run: Callable[..., Any]) -> None:
    assert run(_banco.jobs(t7.deps.session_factory)) == []


@then("nenhum item de job foi criado")
def _entao_sem_item(fabrica: Any, run: Callable[..., Any]) -> None:
    assert run(_conta(fabrica, JobItemRow)) == 0
