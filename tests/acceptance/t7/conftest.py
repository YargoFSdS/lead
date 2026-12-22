"""Fixtures e steps comuns dos cenários da T7 (plano T7, "Convenções dos steps")."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, then, when
from sqlalchemy import update

from app.core.clock import FrozenClock
from app.core.tariffs import load_tariffs
from app.domain.constants import SEED_PAGE_SIZE
from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, JobStatus, Step, StepOutcome
from app.domain.models import StepResult
from app.repositories import job_items, jobs
from app.repositories.models import JobRow
from app.worker.job_state import cancel_job
from tests.acceptance.conftest import ScenarioState
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._worker import (
    T7State,
    ate_o_fim,
    ate_sem_executaveis,
    ciclo,
)
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7 import lotes
from tests.fixtures.t7.ambiente import monta_deps
from tests.fixtures.t7.handlers import BlockingHandler, ChargingHandler, Medidor, ScriptedHandler
from tests.fixtures.t7.sessions import SerialSessionFactory

TARIFFS_T7 = Path(__file__).resolve().parents[2] / "fixtures" / "t7" / "tariffs.toml"
ETAPA = r"(?P<etapa>[A-Z_]+)"
STATUS = r"(?P<status>[A-Z_]+)"


@pytest.fixture
def fabrica(request: pytest.FixtureRequest) -> Any:
    """`@lento` usa sessões com commit real; os demais, a fábrica serial sobre a transação."""
    if request.node.get_closest_marker("lento") is not None:
        return request.getfixturevalue("committed_session_factory")
    return SerialSessionFactory(request.getfixturevalue("session_factory"))


@pytest.fixture
def deps_t7(deps: Deps, fabrica: Any) -> Deps:
    return monta_deps(deps, fabrica=fabrica, tariffs=load_tariffs(TARIFFS_T7))


def _achata(valor: Any) -> Iterator[Any]:
    if isinstance(valor, (list, tuple, set)):
        for v in valor:
            yield from _achata(v)
    elif isinstance(valor, dict):
        for v in valor.values():
            yield from _achata(v)
    else:
        yield valor


async def _limpa(t7: T7State) -> None:
    """Solta bloqueios, cancela tarefas sobras e fecha cobranças e sessões abertas."""
    tarefas: list[asyncio.Task[Any]] = []
    sessoes: list[Any] = []
    for handler in t7.handlers.values():
        if isinstance(handler, BlockingHandler):
            handler.release.set()
        if isinstance(handler, ChargingHandler) and handler.hold is not None:
            handler.hold.set()
    worker_tasks = getattr(t7.worker, "_tasks", None)
    if isinstance(worker_tasks, dict):
        tarefas.extend(worker_tasks)
    for obj in _achata(t7.extra):
        soltar = getattr(obj, "soltar", None)
        if isinstance(soltar, asyncio.Event):
            soltar.set()
        tarefa = getattr(obj, "tarefa", None)
        if isinstance(tarefa, asyncio.Task):
            tarefas.append(tarefa)
        if isinstance(obj, asyncio.Event) and obj is not None:
            obj.set()
        if isinstance(obj, asyncio.Task):
            tarefas.append(obj)
        if hasattr(obj, "rollback") and hasattr(obj, "close"):
            sessoes.append(obj)
    pendentes = [t for t in tarefas if not t.done()]
    for t in pendentes:
        t.cancel()
    if pendentes:
        await asyncio.gather(*pendentes, return_exceptions=True)
    for sessao in sessoes:
        await sessao.rollback()
        await sessao.close()


@pytest.fixture
def t7(deps_t7: Deps, run: Callable[..., Any]) -> Iterator[T7State]:
    medidor = Medidor()
    handlers: dict[Step, Any] = {s: ScriptedHandler(s, medidor=medidor) for s in Step}
    estado = T7State(deps=deps_t7, handlers=handlers, medidor=medidor)
    try:
        yield estado
    finally:
        run(_limpa(estado))


# ---------------------------------------------------------------------------------------------
# ajudantes internos dos steps


def _cria_lote(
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


def _cria_job(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    run: Callable[..., Any],
    *,
    status: JobStatus = JobStatus.RUNNING,
    seeded: bool = False,
    budget: str = "10",
    itens: list[UUID] | None = None,
    semeados: int | None = None,
) -> UUID:
    async def _go() -> UUID:
        now = t7.deps.clock.now()
        async with fabrica() as s:
            job_id = await lotes.cria_job(
                s, ctx.import_id, status=status, seeded=seeded, budget=budget, now=now
            )
            if itens:
                await lotes.poe_itens(s, job_id, itens, Step.REGISTRY, now=now)
            if semeados is not None:
                await jobs.increment_counters(s, job_id, {"worker.companies_seeded": semeados})
            await s.commit()
        return job_id

    ctx.job_id = run(_go())
    return ctx.job_id  # type: ignore[no-any-return]


def _troca_deps(t7: T7State, fabrica: Any, **settings: Any) -> None:
    t7.deps = monta_deps(t7.deps, fabrica=fabrica, tariffs=t7.deps.tariffs, **settings)


def _estado_antes(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    """Guarda as chaves `(empresa, etapa)` dos itens do job antes do `Quando`."""
    if ctx.job_id is None:
        return
    existentes = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    t7.antes["itens"] = {(i.company_id, i.step) for i in existentes}


def _itens_da_etapa(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any], etapa: str | None
) -> list[Any]:
    todos = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    empresa = t7.empresas.get("empresa")
    return [
        i
        for i in todos
        if (etapa is None or i.step == Step[etapa]) and (empresa is None or i.company_id == empresa)
    ]


def _item_unico(
    t7: T7State, ctx: ScenarioState, run: Callable[..., Any], etapa: str | None = None
) -> Any:
    if t7.item is not None and etapa is None:
        alvo = getattr(t7.item, "job_item_id", None) or getattr(t7.item, "id", t7.item)
        for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id)):
            if i.id == alvo:
                return i
        raise AssertionError("o item guardado em t7.item não existe no job")
    achados = _itens_da_etapa(t7, ctx, run, etapa)
    assert len(achados) == 1, f"esperava 1 item, achei {len(achados)}"
    return achados[0]


def _job(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> JobRow:
    return run(_banco.job(t7.deps.session_factory, ctx.job_id))  # type: ignore[no-any-return]


# ---------------------------------------------------------------------------------------------
# Dado


@given(parsers.parse("um lote importado com {n:d} empresas ativas"))
def _dado_lote(
    n: int,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    _cria_lote(n, t7, ctx, fabrica, cnpj_factory, run)


@given("um job gratuito RUNNING sobre o lote, já semeado")
def _dado_job_semeado(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    empresas = t7.extra["lote"]
    _cria_job(
        t7,
        ctx,
        fabrica,
        run,
        seeded=True,
        itens=[cid for cid, _ in empresas],
        semeados=len(empresas),
    )


@given("um job gratuito QUEUED sobre o lote")
def _dado_job_queued(
    t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    _cria_job(t7, ctx, fabrica, run, status=JobStatus.QUEUED)


@given("um job gratuito RUNNING com uma empresa ativa")
def _dado_job_uma_empresa(
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    empresas = _cria_lote(1, t7, ctx, fabrica, cnpj_factory, run)
    t7.empresas["empresa"] = empresas[0][0]
    _cria_job(t7, ctx, fabrica, run)


@given(parsers.parse("um job gratuito RUNNING com {n:d} empresas ativas"))
def _dado_job_n_empresas(
    n: int,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    _cria_lote(n, t7, ctx, fabrica, cnpj_factory, run)
    _cria_job(t7, ctx, fabrica, run)


@given(parsers.parse("MAX_COMPANY_CONCURRENCY igual a {n:d}"))
def _dado_max_empresa(n: int, t7: T7State, fabrica: Any) -> None:
    _troca_deps(t7, fabrica, max_company_concurrency=n)


@given(parsers.parse("MAX_CONCURRENT_JOBS igual a {n:d}"))
def _dado_max_jobs(n: int, t7: T7State, fabrica: Any) -> None:
    _troca_deps(t7, fabrica, max_concurrent_jobs=n)


@given("SEED_PAGE_SIZE igual a 500")
def _dado_seed_page_size() -> None:
    assert SEED_PAGE_SIZE == 500


@given(parsers.parse('um job RUNNING com orçamento de "{valor}" dólar'))
def _dado_job_orcamento(
    valor: str,
    t7: T7State,
    ctx: ScenarioState,
    fabrica: Any,
    cnpj_factory: CnpjFactory,
    run: Callable[..., Any],
) -> None:
    if ctx.import_id is None:
        _cria_lote(0, t7, ctx, fabrica, cnpj_factory, run)
    _cria_job(t7, ctx, fabrica, run, seeded=True, budget=valor)


@given("nenhum outro item pendente no job")
def _dado_sem_outro_item(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    assert all(i.status != JobItemStatus.PENDING for i in itens) or len(itens) <= 1


@given(
    parsers.re(rf"que a etapa {ETAPA} devolve DONE e não propõe etapa seguinte"),
)
def _dado_etapa_sem_proxima(etapa: str, t7: T7State) -> None:
    t7.handlers[Step[etapa]].script(StepResult(outcome=StepOutcome.DONE, next_step=None))


# ---------------------------------------------------------------------------------------------
# Quando


@when("o worker executa um ciclo")
def _quando_ciclo(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    _estado_antes(t7, ctx, run)
    ciclo(run, t7)


@when("o worker processa o job até o fim")
def _quando_ate_o_fim(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    _estado_antes(t7, ctx, run)
    ate_o_fim(run, t7, ctx.job_id)


@when("o worker processa o job até não haver mais itens executáveis")
def _quando_ate_sem_executaveis(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    _estado_antes(t7, ctx, run)
    ate_sem_executaveis(run, t7)


@when(parsers.re(rf"o worker processa o item {ETAPA} da empresa"))
def _quando_item_da_empresa(
    etapa: str, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    empresa = t7.empresas["empresa"]
    passo = Step[etapa]

    async def _prepara() -> None:
        now = t7.deps.clock.now()
        if await _banco.item(fabrica, ctx.job_id, empresa, passo) is None:
            async with fabrica() as s:
                await lotes.poe_itens(s, ctx.job_id, [empresa], passo, now=now)
                await s.commit()
        async with fabrica() as s:
            await s.execute(
                update(JobRow)
                .where(JobRow.id == ctx.job_id, JobRow.seeded_at.is_(None))
                .values(seeded_at=now)
            )
            await s.commit()

    run(_prepara())
    _estado_antes(t7, ctx, run)
    ciclo(run, t7)


async def _reserva(t7: T7State, ctx: ScenarioState, fabrica: Any, limite: int) -> list[Any]:
    async with fabrica() as s:
        itens = await job_items.claim_items(
            s, now=t7.deps.clock.now(), limit=limite, job_id=ctx.job_id
        )
        await s.commit()
    return list(itens)


@when("uma tarefa reserva itens")
def _quando_reserva(t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]) -> None:
    t7.claimed = run(_reserva(t7, ctx, fabrica, 50))


@when(parsers.parse("uma tarefa reserva {n:d} itens"))
def _quando_reserva_n(
    n: int, t7: T7State, ctx: ScenarioState, fabrica: Any, run: Callable[..., Any]
) -> None:
    t7.claimed = run(_reserva(t7, ctx, fabrica, n))


@when("o job é cancelado")
def _quando_cancela(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    run(cancel_job(t7.deps, ctx.job_id))


# ---------------------------------------------------------------------------------------------
# Então


@then(parsers.parse("a reserva devolve {n:d} itens"))
def _entao_reserva_n(n: int, t7: T7State) -> None:
    assert len(t7.claimed) == n


@then("a reserva devolve 1 item")
def _entao_reserva_um(t7: T7State) -> None:
    assert len(t7.claimed) == 1


@then(parsers.parse('o item fica FAILED com o código "{codigo}"'))
def _entao_item_failed(
    codigo: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    item = _item_unico(t7, ctx, run)
    assert item.status == JobItemStatus.FAILED
    assert item.error_code == codigo


@then(parsers.re(rf"o item {ETAPA} (?:da empresa )?fica {STATUS}"))
def _entao_item_fica(
    etapa: str, status: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    assert _item_unico(t7, ctx, run, etapa).status == JobItemStatus[status]


@then(parsers.re(rf"o item {ETAPA} da empresa está WAITING_BUDGET"))
def _entao_item_waiting(
    etapa: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    assert _item_unico(t7, ctx, run, etapa).status == JobItemStatus.WAITING_BUDGET


@then(parsers.re(r"a próxima etapa criada para a empresa é (?P<proxima>[A-Z_]+|nenhuma)"))
def _entao_proxima(proxima: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    antes = t7.antes.get("itens", set())
    atuais = {
        (i.company_id, i.step) for i in run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    }
    novos = atuais - antes
    if proxima == "nenhuma":
        assert not novos
    else:
        assert (t7.empresas["empresa"], Step[proxima]) in novos


@then(parsers.re(rf"a etapa {ETAPA} foi executada (?P<n>\d+) vez(?:es)? para a empresa"))
def _entao_executada(etapa: str, n: str, t7: T7State) -> None:
    assert t7.handlers[Step[etapa]].executions(t7.empresas["empresa"]) == int(n)


@then(parsers.re(rf"a etapa {ETAPA} não foi executada"))
def _entao_nao_executada(etapa: str, t7: T7State) -> None:
    handler = t7.handlers.get(Step[etapa])
    assert handler is None or handler.executions() == 0


@then("nenhum item do job está PENDING nem RUNNING")
def _entao_sem_abertos(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    contagem = run(_banco.contagem_por_status(t7.deps.session_factory, ctx.job_id))
    assert contagem.get(JobItemStatus.PENDING, 0) == 0
    assert contagem.get(JobItemStatus.RUNNING, 0) == 0


@then(parsers.re(rf"o job tem (?P<n>\d+) itens da etapa {ETAPA}"))
def _entao_itens_da_etapa(
    n: str, etapa: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    itens = run(_banco.itens(t7.deps.session_factory, ctx.job_id))
    assert sum(1 for i in itens if i.step == Step[etapa]) == int(n)


@then("o job não tem itens")
def _entao_sem_itens(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    assert run(_banco.itens(t7.deps.session_factory, ctx.job_id)) == []


@then(parsers.re(rf"o job (?:pausado )?continua {STATUS}"))
def _entao_job_continua(
    status: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    assert _job(t7, ctx, run).status == JobStatus[status]


@then(parsers.re(rf"o job (?:pausado )?continua {STATUS}, com data de término preenchida"))
def _entao_job_continua_com_termino(
    status: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    job = _job(t7, ctx, run)
    assert job.status == JobStatus[status]
    assert job.finished_at is not None


@then(parsers.re(rf"o job fica {STATUS} com data de término preenchida"))
def _entao_job_fica_com_termino(
    status: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]
) -> None:
    job = _job(t7, ctx, run)
    assert job.status == JobStatus[status]
    assert job.finished_at is not None


@then("o job tem data de término preenchida")
def _entao_job_termino(t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    assert _job(t7, ctx, run).finished_at is not None


@then(parsers.parse('o valor reservado do job é "{valor}"'))
def _entao_reservado(valor: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    assert _job(t7, ctx, run).reserved_usd == Decimal(valor)


@then(parsers.parse('o valor gasto do job é "{valor}"'))
def _entao_gasto(valor: str, t7: T7State, ctx: ScenarioState, run: Callable[..., Any]) -> None:
    assert _job(t7, ctx, run).spent_usd == Decimal(valor)


@then("nenhuma linha de uso do provedor fica com custo real nulo")
def _entao_usos_liquidados(t7: T7State, run: Callable[..., Any]) -> None:
    usos = run(_banco.usos(t7.deps.session_factory))
    assert all(u.actual_cost_usd is not None for u in usos)


@then("nenhuma linha de uso do provedor foi gravada")
def _entao_sem_usos(t7: T7State, run: Callable[..., Any]) -> None:
    assert run(_banco.usos(t7.deps.session_factory)) == []


@then("nenhuma reserva de orçamento foi feita")
def _entao_sem_reserva(t7: T7State, run: Callable[..., Any]) -> None:
    for job in run(_banco.jobs(t7.deps.session_factory)):
        assert job.reserved_usd == 0
        assert job.spent_usd == 0


@then(parsers.parse('o texto "{texto}" não aparece no log'))
def _entao_texto_fora_do_log(texto: str, log_lines: list[str]) -> None:
    assert not any(texto in linha for linha in log_lines)


# Reexportado para os módulos de cenário; evita aviso de importação não usada.
__all__ = ["FrozenClock"]
