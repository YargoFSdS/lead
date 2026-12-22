"""Cenários de `t7/semeadura_e_encadeamento.feature` (R3, R7, R8, R11, R15, R23)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import select

from app.core.errors import PermanentError
from app.domain.enums import (
    CompanyDomainState,
    Eligibility,
    JobItemStatus,
    JobStatus,
    Step,
    StepOutcome,
)
from app.domain.models import JobOptions, StepContext, StepResult
from app.domain.pipeline import DEFAULT_NEXT
from app.repositories import companies, job_items, jobs
from app.repositories.models import CompanyRow
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._worker import (
    T7State,
    ate_o_fim,
    ciclo,
    novo_worker,
    semeia_por_completo,
)
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7 import lotes
from tests.fixtures.t7.handlers import BlockingHandler, ScriptedHandler

scenarios("t7/semeadura_e_encadeamento.feature")

ETAPA = r"(?P<etapa>[A-Z_]+)"
FREE_STEPS = (Step.REGISTRY, Step.DOMAIN_FREE, Step.CONTACTS, Step.VALIDATE_FREE)


# ---------------------------------------------------------------------------------------------
# ajudantes


def _opcoes(texto: str) -> JobOptions:
    return JobOptions() if texto == "nenhuma" else JobOptions(**{texto: True})


async def _ordem(fabrica: Any, import_id: UUID) -> list[tuple[UUID, str]]:
    """Empresas do lote na ordem de semeadura: `(cnpj_root, is_head DESC, cnpj)`."""
    async with fabrica() as s:
        linhas = (
            await s.execute(
                select(
                    CompanyRow.id, CompanyRow.cnpj, CompanyRow.cnpj_root, CompanyRow.is_head
                ).where(CompanyRow.import_id == import_id)
            )
        ).all()
    ordenadas = sorted(linhas, key=lambda r: (r.cnpj_root, not r.is_head, r.cnpj))
    return [(r.id, r.cnpj) for r in ordenadas]


def _espiona_leituras(t7: T7State, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str | None, int]]:
    """Troca `companies.list_companies_for_seeding` por um espião que chama a original."""
    original = companies.list_companies_for_seeding
    leituras: list[tuple[str | None, int]] = []

    async def espiao(*args: Any, **kwargs: Any) -> Any:
        resultado = await original(*args, **kwargs)
        leituras.append((kwargs.get("after_cnpj"), len(resultado)))
        return resultado

    monkeypatch.setattr(companies, "list_companies_for_seeding", espiao)
    t7.extra["leituras"] = leituras
    return leituras


def _lote(
    n: int,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> list[tuple[UUID, str]]:
    async def _go() -> tuple[UUID, list[tuple[UUID, str]]]:
        async with fabrica() as s:
            resultado = await lotes.cria_lote(s, cnpj_factory, n, now=t7.deps.clock.now())
            await s.commit()
        return resultado

    ctx.import_id, empresas = run(_go())
    t7.extra["lote"] = empresas
    return empresas


def _job(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
    **kwargs: Any,
) -> UUID:
    async def _go() -> UUID:
        async with fabrica() as s:
            job_id = await lotes.cria_job(s, ctx.import_id, now=t7.deps.clock.now(), **kwargs)
            await s.commit()
        return job_id

    job_id: UUID = run(_go())
    ctx.job_id = job_id
    return job_id


def _job_parcial(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
    *,
    status: JobStatus,
    status_dos_itens: JobItemStatus,
    n: int = 500,
) -> None:
    """Job com as primeiras `n` empresas semeadas, cursor gravado e `seeded_at` nulo."""
    ordem = run(_ordem(fabrica, ctx.import_id))
    semeadas = ordem[:n]
    t7.extra["cursor"] = semeadas[-1][1]

    async def _go() -> None:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            job_id = await lotes.cria_job(s, ctx.import_id, status=status, now=now)
            await lotes.poe_itens(
                s, job_id, [c for c, _ in semeadas], Step.REGISTRY, status=status_dos_itens, now=now
            )
            await jobs.set_seed_progress(s, job_id, cursor=semeadas[-1][1], done=False, now=now)
            await jobs.increment_counters(s, job_id, {"worker.companies_seeded": n})
            await s.commit()
        ctx.job_id = job_id

    run(_go())


def _uma_empresa(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _lote(1, t7, ctx, fabrica, cnpj_factory, run)
    t7.empresas["empresa"] = empresas[0][0]


def _poe_item(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any], etapa: Step
) -> None:
    async def _go() -> None:
        async with fabrica() as s:
            await lotes.poe_itens(
                s, ctx.job_id, [t7.empresas["empresa"]], etapa, now=t7.deps.clock.now()
            )
            await s.commit()

    run(_go())


class _RegistryMarcaElegibilidade(ScriptedHandler):
    """Handler de REGISTRY que grava a elegibilidade da empresa e não propõe etapa."""

    def __init__(self, fabrica: Any, clock: Any, elegibilidade: Eligibility, **kw: Any) -> None:
        super().__init__(Step.REGISTRY, **kw)
        self._fabrica = fabrica
        self._clock = clock
        self._elegibilidade = elegibilidade

    async def _body(self, ctx: StepContext) -> StepResult:
        async with self._fabrica() as s:
            await companies.set_eligibility(
                s, ctx.company_id, self._elegibilidade, now=self._clock.now()
            )
            await s.commit()
        return StepResult(outcome=StepOutcome.DONE, next_step=None)


# ---------------------------------------------------------------------------------------------
# Dado: semeadura


@given(
    parsers.re(
        r"um lote importado com (?P<n>\d+) empresas, entre elas a matriz e (?P<f>\d+) filiais "
        r'da raiz "(?P<raiz>[^"]*)"'
    )
)
def _dado_lote_com_raiz(
    n: str,
    f: str,
    raiz: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    total, filiais = int(n), int(f)

    async def _go() -> tuple[UUID, list[tuple[UUID, str]], list[tuple[UUID, str]]]:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            import_id, outras = await lotes.cria_lote(s, cnpj_factory, total - 1 - filiais, now=now)
            da_raiz = await lotes.cria_raiz(s, cnpj_factory, import_id, filiais=filiais, now=now)
            await s.commit()
        return import_id, outras, da_raiz

    ctx.import_id, outras, da_raiz = run(_go())
    t7.extra["lote"] = outras + da_raiz
    t7.extra[f"raiz_{raiz}"] = da_raiz  # a matriz é o primeiro elemento


@given(parsers.re(r"um job gratuito QUEUED sobre o lote com max_companies igual a (?P<m>\d+)"))
def _dado_job_max(
    m: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _job(t7, ctx, fabrica, run, status=JobStatus.QUEUED, max_companies=int(m))


@given(
    "um job gratuito RUNNING sobre o lote, interrompido depois de semear 500 empresas, "
    "com o cursor de semeadura gravado"
)
def _dado_job_interrompido(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _job_parcial(
        t7, ctx, fabrica, run, status=JobStatus.RUNNING, status_dos_itens=JobItemStatus.PENDING
    )


@given(
    "um job PAUSED_BUDGET sobre o lote com a primeira página semeada, todos os seus itens "
    "concluídos e a semeadura ainda não terminada"
)
def _dado_job_pausado(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _job_parcial(
        t7, ctx, fabrica, run, status=JobStatus.PAUSED_BUDGET, status_dos_itens=JobItemStatus.DONE
    )


# ---------------------------------------------------------------------------------------------
# Quando: semeadura


@when("o worker semeia o job por completo")
def _quando_semeia(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _espiona_leituras(t7, monkeypatch)
    semeia_por_completo(run, t7, ctx.job_id)


@when("um novo worker semeia o job por completo")
def _quando_novo_worker_semeia(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _espiona_leituras(t7, monkeypatch)
    t7.worker = None
    novo_worker(run, t7)
    semeia_por_completo(run, t7, ctx.job_id)


@when("o worker executa um ciclo sem concluir nenhum item")
def _quando_ciclo_sem_concluir(t7: T7State, run: Callable[..., Any]) -> None:
    t7.handlers[Step.REGISTRY] = BlockingHandler(Step.REGISTRY, medidor=t7.medidor)
    worker = novo_worker(run, t7)
    run(worker.run_cycle())


# ---------------------------------------------------------------------------------------------
# Então: semeadura


@then("o job tem 1200 itens da etapa REGISTRY e nenhum item de outra etapa")
def _entao_so_registry(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    assert len(itens) == 1200
    assert {i.step for i in itens} == {Step.REGISTRY}


@then("nenhuma leitura de empresas trouxe mais de 500 linhas")
def _entao_paginas(t7: T7State) -> None:
    leituras = t7.extra["leituras"]
    assert leituras, "nenhuma leitura de empresas foi feita"
    assert max(n for _, n in leituras) <= 500


@then("os itens foram criados em ordem de raiz de CNPJ")
def _entao_ordem_de_raiz(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    async def _raizes() -> dict[UUID, str]:
        async with t7.deps.session_factory() as s:
            linhas = await s.execute(
                select(CompanyRow.id, CompanyRow.cnpj_root).where(
                    CompanyRow.import_id == ctx.import_id
                )
            )
            return dict(linhas.all())

    raizes = run(_raizes())
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    sequencia = [raizes[i.company_id] for i in itens]
    assert sequencia, "nenhum item criado"
    assert sequencia == sorted(sequencia)


@then(
    parsers.re(r'o item da matriz da raiz "(?P<raiz>[^"]*)" foi criado antes dos itens das filiais')
)
def _entao_matriz_antes(
    raiz: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    da_raiz = t7.extra[f"raiz_{raiz}"]
    matriz, filiais = da_raiz[0][0], [c for c, _ in da_raiz[1:]]
    assert filiais
    seq = {i.company_id: i.seq for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id))}
    assert all(seq[matriz] < seq[f] for f in filiais)


@then("a semeadura do job fica marcada como terminada")
def _entao_semeadura_terminada(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    assert run(_banco.job(t7.deps.session_factory, ctx.job_id)).seeded_at is not None


@then(parsers.re(r"as (?P<n>\d+) empresas semeadas são as primeiras na ordem de raiz de CNPJ"))
def _entao_primeiras(
    n: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    esperadas = {c for c, _ in run(_ordem(fabrica, ctx.import_id))[: int(n)]}
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    assert {i.company_id for i in itens} == esperadas


@then("todos os itens da etapa REGISTRY ficam DONE")
def _entao_todos_done(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    itens = [
        i for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id)) if i.step == Step.REGISTRY
    ]
    assert itens
    assert all(i.status == JobItemStatus.DONE for i in itens)


@then("nenhuma empresa tem dois itens da mesma etapa")
def _entao_sem_duplicados(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    chaves = [
        (i.company_id, i.step) for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    ]
    assert len(chaves) == len(set(chaves))


@then("a primeira leitura de empresas do novo worker começou depois do cursor gravado")
def _entao_primeira_leitura(t7: T7State) -> None:
    leituras = t7.extra["leituras"]
    assert leituras, "nenhuma leitura de empresas foi feita"
    assert leituras[0][0] == t7.extra["cursor"]


# ---------------------------------------------------------------------------------------------
# R7: encadeamento


@given(parsers.re(r"um job RUNNING com as opções (?P<opcoes>[a-z_]+)"))
def _dado_job_opcoes(
    opcoes: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    _uma_empresa(t7, ctx, fabrica, cnpj_factory, run)
    _job(t7, ctx, fabrica, run, options=_opcoes(opcoes))


@given("um job RUNNING com todas as opções pagas habilitadas")
def _dado_job_todas_opcoes(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    _uma_empresa(t7, ctx, fabrica, cnpj_factory, run)
    _job(
        t7,
        ctx,
        fabrica,
        run,
        options=JobOptions(search_enabled=True, llm_enabled=True, email_verification_enabled=True),
    )


@given(parsers.re(rf"uma empresa do lote com o item {ETAPA} PENDING"))
def _dado_empresa_com_item(
    etapa: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _poe_item(t7, ctx, fabrica, run, Step[etapa])


@given(
    parsers.re(
        rf"uma empresa do lote com estado de domínio (?P<estado>[A-Z_]+) e o item {ETAPA} PENDING"
    )
)
def _dado_empresa_com_estado(
    estado: str,
    etapa: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
) -> None:
    async def _go() -> None:
        async with fabrica() as s:
            await companies.set_domain_state(
                s,
                t7.empresas["empresa"],
                CompanyDomainState[estado],
                now=t7.deps.clock.now(),
            )
            await s.commit()

    run(_go())
    _poe_item(t7, ctx, fabrica, run, Step[etapa])


@given(
    parsers.re(
        rf"que a etapa {ETAPA} devolve (?P<resultado>DONE|SKIPPED) propondo a etapa "
        r"(?P<proposta>[A-Z_]+|nenhuma)"
    )
)
def _dado_etapa_devolve(etapa: str, resultado: str, proposta: str, t7: T7State) -> None:
    proxima = None if proposta == "nenhuma" else Step[proposta]
    t7.handlers[Step[etapa]].script(StepResult(outcome=StepOutcome[resultado], next_step=proxima))


@given(
    parsers.re(
        r"que a etapa REGISTRY marca a empresa como (?P<elegibilidade>[A-Z_]+) "
        r"e não propõe etapa seguinte"
    )
)
def _dado_registry_marca(elegibilidade: str, t7: T7State, fabrica: Any) -> None:
    t7.handlers[Step.REGISTRY] = _RegistryMarcaElegibilidade(
        fabrica, t7.deps.clock, Eligibility[elegibilidade], medidor=t7.medidor
    )


@then("a empresa tem apenas o item REGISTRY")
def _entao_apenas_registry(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    itens = [
        i
        for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id))
        if i.company_id == t7.empresas["empresa"]
    ]
    assert [i.step for i in itens] == [Step.REGISTRY]


@given("que a etapa DOMAIN_FREE falha de forma definitiva para a empresa")
def _dado_falha_definitiva(t7: T7State) -> None:
    t7.handlers[Step.DOMAIN_FREE].script(
        PermanentError("", error_code="DOMAIN_TEST_ERROR"), company_id=t7.empresas["empresa"]
    )


@then("nenhuma etapa posterior a DOMAIN_FREE foi criada para a empresa")
def _entao_sem_posteriores(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    etapas = {
        i.step
        for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id))
        if i.company_id == t7.empresas["empresa"]
    }
    assert Step.DOMAIN_FREE in etapas
    assert etapas <= {Step.REGISTRY, Step.DOMAIN_FREE}


# ---------------------------------------------------------------------------------------------
# R7: concluir e criar a seguinte é uma única operação


@given("que a gravação da etapa seguinte falha ao concluir a etapa REGISTRY")
def _dado_gravacao_falha(t7: T7State, monkeypatch: pytest.MonkeyPatch) -> None:
    original = job_items.complete_item

    async def falha_depois(*args: Any, **kwargs: Any) -> bool:
        await original(*args, **kwargs)
        raise RuntimeError("falha injetada depois de concluir")

    monkeypatch.setattr(job_items, "complete_item", falha_depois)
    t7.extra["complete_item_original"] = original


@then("o item REGISTRY não fica DONE")
def _entao_registry_nao_done(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    itens = [
        i for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id)) if i.step == Step.REGISTRY
    ]
    assert len(itens) == 1
    assert itens[0].status != JobItemStatus.DONE


@then("o item volta a ser executado depois que a posse expira")
def _entao_reexecutado(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(job_items, "complete_item", t7.extra["complete_item_original"])
    t7.deps.clock.advance(421)
    ciclo(run, t7)
    assert t7.handlers[Step.REGISTRY].executions(t7.empresas["empresa"]) == 2


# ---------------------------------------------------------------------------------------------
# R8: prioridade e rodízio


@given(
    parsers.re(
        r'um job gratuito RUNNING com as empresas "(?P<a>[^"]*)", "(?P<b>[^"]*)" '
        r'e "(?P<c>[^"]*)" semeadas nessa ordem'
    )
)
def _dado_tres_empresas(
    a: str,
    b: str,
    c: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _lote(3, t7, ctx, fabrica, cnpj_factory, run)
    for nome, (cid, _) in zip((a, b, c), empresas, strict=True):
        t7.empresas[nome] = cid
    job_id = _job(t7, ctx, fabrica, run, seeded=True)

    async def _go() -> None:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            for cid, _ in empresas:
                await lotes.poe_itens(s, job_id, [cid], Step.REGISTRY, now=now)
            await jobs.increment_counters(s, job_id, {"worker.companies_seeded": 3})
            await s.commit()

    run(_go())


def _posicoes(t7: T7State, nome: str, etapa: Step | None = None) -> list[int]:
    cid = t7.empresas[nome]
    return [
        i
        for i, (empresa, passo) in enumerate(t7.medidor.terminos)
        if empresa == cid and (etapa is None or passo == etapa)
    ]


@then(
    parsers.re(
        r'todas as etapas de "(?P<antes>[^"]*)" terminam antes da etapa REGISTRY de '
        r'"(?P<depois>[^"]*)"'
    )
)
def _entao_prioridade(antes: str, depois: str, t7: T7State) -> None:
    das_primeiras = _posicoes(t7, antes)
    registry_seguinte = _posicoes(t7, depois, Step.REGISTRY)
    assert len(das_primeiras) >= 2, "a empresa deveria ter percorrido várias etapas"
    assert registry_seguinte
    assert max(das_primeiras) < min(registry_seguinte)


@given(
    parsers.re(
        r'dois jobs gratuitos RUNNING, "(?P<j1>[^"]*)" e "(?P<j2>[^"]*)", '
        r"cada um com (?P<n>\d+) empresas ativas"
    )
)
def _dado_dois_jobs(
    j1: str,
    j2: str,
    n: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    for nome in (j1, j2):
        empresas = _lote(int(n), t7, ctx, fabrica, cnpj_factory, run)
        job_id = _job(t7, ctx, fabrica, run, seeded=True)

        async def _go(job_id: UUID = job_id, empresas: list[tuple[UUID, str]] = empresas) -> None:
            async with fabrica() as s:
                await lotes.poe_itens(
                    s, job_id, [c for c, _ in empresas], Step.REGISTRY, now=t7.deps.clock.now()
                )
                await jobs.increment_counters(s, job_id, {"worker.companies_seeded": len(empresas)})
                await s.commit()

        run(_go())
        t7.jobs[nome] = job_id
        t7.deps.clock.advance(1)
    ctx.job_id = t7.jobs[j1]


@when(parsers.re(r"o worker executa (?P<n>\d+) reservas seguidas"))
def _quando_reservas(n: str, t7: T7State, run: Callable[..., Any]) -> None:
    for _ in range(int(n)):
        ciclo(run, t7)


@then(
    parsers.re(
        r'a primeira reserva entrega um item de "(?P<j1>[^"]*)" e a segunda um item de '
        r'"(?P<j2>[^"]*)"'
    )
)
def _entao_alternancia(j1: str, j2: str, t7: T7State) -> None:
    calls = t7.handlers[Step.REGISTRY].calls
    assert len(calls) == 2
    assert calls[0].job_id == t7.jobs[j1]
    assert calls[1].job_id == t7.jobs[j2]


# ---------------------------------------------------------------------------------------------
# R11: SKIPPED e segunda passada


@given(
    parsers.re(
        r'que a etapa REGISTRY devolve SKIPPED para a empresa, com o contador "(?P<chave>[^"]*)" '
        r"igual a (?P<n>\d+)"
    )
)
def _dado_registry_skipped(chave: str, n: str, t7: T7State) -> None:
    t7.handlers[Step.REGISTRY].script(
        StepResult(
            outcome=StepOutcome.SKIPPED,
            next_step=DEFAULT_NEXT[Step.REGISTRY],
            counters={chave: int(n)},
        )
    )


@given(
    parsers.re(
        r"um lote importado com (?P<n>\d+) empresas ativas, já processado por um job gratuito "
        r"COMPLETED"
    )
)
def _dado_lote_processado(
    n: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    _lote(int(n), t7, ctx, fabrica, cnpj_factory, run)
    t7.jobs["primeiro"] = _job(t7, ctx, fabrica, run, status=JobStatus.COMPLETED, seeded=True)


@given("um novo job com verificação de e-mail habilitada sobre o mesmo lote")
def _dado_novo_job(t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]) -> None:
    t7.deps.clock.advance(1)
    _job(
        t7,
        ctx,
        fabrica,
        run,
        status=JobStatus.QUEUED,
        options=JobOptions(email_verification_enabled=True),
    )


@given("que as etapas gratuitas devolvem SKIPPED para todas as empresas")
def _dado_gratuitas_skipped(t7: T7State) -> None:
    for etapa in FREE_STEPS:
        t7.handlers[etapa].script(
            StepResult(outcome=StepOutcome.SKIPPED, next_step=DEFAULT_NEXT[etapa])
        )


@when("o worker processa o novo job até o fim")
def _quando_novo_job(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    ate_o_fim(run, t7, ctx.job_id)


@then("os itens das etapas gratuitas do novo job ficam SKIPPED")
def _entao_gratuitas_skipped(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    itens = [
        i for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id)) if i.step in FREE_STEPS
    ]
    # sem DOMAIN_PAID permitido, DOMAIN_FREE vai direto a VALIDATE_FREE (00 §5.5): sem CONTACTS
    alcancadas = {Step.REGISTRY, Step.DOMAIN_FREE, Step.VALIDATE_FREE}
    assert {i.step for i in itens} == alcancadas
    assert len(itens) == 5 * len(alcancadas)
    assert all(i.status == JobItemStatus.SKIPPED for i in itens)


@then("apenas os itens VALIDATE_PAID ficam DONE")
def _entao_apenas_validate_paid(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    feitos = [
        i
        for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id))
        if i.status == JobItemStatus.DONE
    ]
    assert len(feitos) == 5
    assert {i.step for i in feitos} == {Step.VALIDATE_PAID}
