"""Worker I: partida e ciclo sem itens (T7-23; spec 07 R2, R3, R15, R16, R23). Banco real."""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import pkgutil
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.errors import ConfigError
from app.core.tariffs import load_tariffs
from app.domain import constants
from app.domain.counters import COUNTER_KEYS
from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, JobStatus, Step, StepOutcome
from app.domain.models import JobOptions, StepContext, StepResult
from app.domain.ports import StepHandler
from app.repositories import job_items as items_repo
from app.repositories.models import JobItemRow, JobRow, ProviderUsageRow
from app.worker import executor, runner
from app.worker.runner import Worker
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7.ambiente import monta_deps
from tests.fixtures.t7.handlers import BlockingHandler, ChargingHandler, ScriptedHandler
from tests.fixtures.t7.lotes import cria_job, cria_lote, poe_itens

TARIFFS_T7 = Path(__file__).resolve().parents[2] / "fixtures" / "t7" / "tariffs.toml"

Q = JobStatus.QUEUED
R = JobStatus.RUNNING
P = JobStatus.PAUSED_BUDGET
X = JobStatus.CANCELLED


def db_test(fn: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    """Roda o teste async no laço da fixture `run` (a mesma da conexão de `db_session`)."""
    sig = inspect.signature(fn)
    extra = inspect.Parameter("run", inspect.Parameter.KEYWORD_ONLY)

    def wrapper(*args: Any, run: Callable[[Awaitable[None]], None], **kwargs: Any) -> None:
        run(fn(*args, **kwargs))

    wrapper.__signature__ = sig.replace(parameters=[*sig.parameters.values(), extra])  # type: ignore[attr-defined]
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


async def _job(db: AsyncSession, id_: UUID) -> JobRow:
    row = await db.scalar(
        select(JobRow).where(JobRow.id == id_).execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def _itens(db: AsyncSession, job_id: UUID) -> list[JobItemRow]:
    rows = await db.scalars(
        select(JobItemRow)
        .where(JobItemRow.job_id == job_id)
        .order_by(JobItemRow.seq)
        .execution_options(populate_existing=True)
    )
    return list(rows)


def _worker(deps: Deps, handlers: dict[Step, StepHandler], **kw: Any) -> Worker:
    import random

    return Worker(deps, handlers, rng=random.Random(0), **kw)


def _worker_sem_reserva(deps: Deps, handlers: dict[Step, StepHandler]) -> Worker:
    """Worker que semeia mas não dispara itens (`_remaining_items = 0`)."""
    w = _worker(deps, handlers)
    w._remaining_items = 0
    return w


def _limita_jobs(deps: Deps, n: int) -> Deps:
    return replace(deps, settings=deps.settings.model_copy(update={"max_concurrent_jobs": n}))


# ---------- construtor e start ----------


@db_test
async def test_start_liquida_reserva_orfa(
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    from app.repositories import provider_usage as usage_repo
    from app.repositories.types import ProviderUsageCreate

    import_id, _ = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, status=R, now=TEST_NOW)
    await db_session.execute(
        update(JobRow).where(JobRow.id == job_id).values(reserved_usd=Decimal("0.005"))
    )
    usage_id = await usage_repo.record_usage(
        db_session,
        ProviderUsageCreate(
            job_id=job_id,
            provider="brave",
            operation="search",
            units=1,
            estimated_cost_usd=Decimal("0.005"),
        ),
        now=TEST_NOW,
    )
    await db_session.flush()
    before = await _job(db_session, job_id)
    spent_before = before.spent_usd

    await _worker(deps, handlers).start()

    job = await _job(db_session, job_id)
    assert job.reserved_usd == 0
    assert job.spent_usd == spent_before + Decimal("0.005")
    rows = (
        await db_session.scalars(
            select(ProviderUsageRow)
            .where(ProviderUsageRow.job_id == job_id)
            .execution_options(populate_existing=True)
        )
    ).all()
    assert len(rows) == 1
    assert rows[0].id == usage_id
    assert rows[0].actual_cost_usd == Decimal("0.005")
    assert rows[0].metadata_minimized["outcome"] == "orphan"
    eventos = [json.loads(line)["event"] for line in log_lines]
    assert "budget.orphan_settled" in eventos
    assert "worker.start" in eventos


@db_test
async def test_start_recusa_timeout_injetado_incoerente(
    deps: Deps, handlers: dict[Step, StepHandler]
) -> None:
    with pytest.raises(ConfigError):
        await _worker(deps, handlers, step_timeout_seconds=500).start()


@db_test
async def test_start_recusa_constante_incoerente(
    deps: Deps, handlers: dict[Step, StepHandler], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "STEP_TIMEOUT_SECONDS", 420)
    with pytest.raises(ConfigError):
        await _worker(deps, handlers).start()


def test_durações_none_leem_as_constantes_na_construcao(
    deps: Deps, handlers: dict[Step, StepHandler], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "STEP_TIMEOUT_SECONDS", 7)
    w = Worker(deps, handlers)
    monkeypatch.setattr(constants, "STEP_TIMEOUT_SECONDS", 9)
    assert w._step_timeout_seconds == 7
    assert w._shutdown_grace_seconds == constants.SHUTDOWN_GRACE_SECONDS
    assert w._idle_sleep_seconds == constants.WORKER_IDLE_SLEEP_SECONDS
    assert w._rng is not None
    assert w._tasks == {}
    assert w._remaining_items is None
    assert w.last_cycle_seeded is False


# ---------- semeadura no ciclo ----------


@db_test
async def test_ciclo_semeia_uma_pagina_e_respeita_o_limiar(
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1200, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, status=R, now=TEST_NOW)
    w = _worker_sem_reserva(deps, handlers)
    await w.start()
    assert await w.run_cycle() == 0
    assert w.last_cycle_seeded is True
    assert len(await _itens(db_session, job_id)) == 500
    # 500 REGISTRY PENDING: o limiar (< SEED_PAGE_SIZE) impede a página seguinte
    assert await w.run_cycle() == 0
    assert w.last_cycle_seeded is False
    assert len(await _itens(db_session, job_id)) == 500


@db_test
async def test_ciclo_semeia_quando_fila_baixa(
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1200, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, status=R, now=TEST_NOW)
    w = _worker_sem_reserva(deps, handlers)
    await w.run_cycle()
    await db_session.execute(
        update(JobItemRow)
        .where(JobItemRow.id.in_([i.id for i in (await _itens(db_session, job_id))[:10]]))
        .values(status=JobItemStatus.DONE)
    )
    await db_session.flush()
    await w.run_cycle()
    assert w.last_cycle_seeded is True
    assert len(await _itens(db_session, job_id)) == 1000


@db_test
async def test_so_semeia_jobs_abertos_e_nao_semeados(
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
) -> None:
    deps = _limita_jobs(deps, 1)
    import_id, _ = await cria_lote(db_session, cnpj_factory, 3, now=TEST_NOW)
    cancelado = await cria_job(db_session, import_id, status=X, now=TEST_NOW)
    pausado = await cria_job(db_session, import_id, status=P, now=TEST_NOW)
    fila = await cria_job(db_session, import_id, status=Q, now=TEST_NOW)
    # o pausado sem finished_at ocupa a única vaga: o job da fila segue QUEUED
    await _worker_sem_reserva(deps, handlers).run_cycle()
    assert await _itens(db_session, cancelado) == []
    assert await _itens(db_session, fila) == []
    assert (await _job(db_session, fila)).status is Q
    assert len(await _itens(db_session, pausado)) == 3


@db_test
async def test_falha_de_coordenacao_derruba_so_o_job(
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.worker import seeding

    import_id, _ = await cria_lote(db_session, cnpj_factory, 3, now=TEST_NOW)
    a = await cria_job(db_session, import_id, status=R, now=TEST_NOW)
    b = await cria_job(db_session, import_id, status=R, now=TEST_NOW)
    original = seeding.seed_next_page

    async def _quebra(d: Deps, job: JobRow) -> bool:
        if job.id == a:
            raise RuntimeError("falha")
        return await original(d, job)

    monkeypatch.setattr(runner.seeding, "seed_next_page", _quebra)
    await _worker_sem_reserva(deps, handlers).run_cycle()
    ja = await _job(db_session, a)
    assert ja.status is JobStatus.FAILED
    assert ja.counters["worker.job_errors"] == 1
    assert len(await _itens(db_session, b)) == 3


# ---------- finalização antes da admissão (D1) ----------


@db_test
async def test_finaliza_e_admite_no_mesmo_ciclo(
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
) -> None:
    deps = _limita_jobs(deps, 1)
    import_id, empresas = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    velho = await cria_job(db_session, import_id, status=R, seeded=True, now=TEST_NOW)
    await poe_itens(
        db_session,
        velho,
        [empresas[0][0]],
        Step.REGISTRY,
        status=JobItemStatus.DONE,
        now=TEST_NOW,
    )
    novo = await cria_job(db_session, import_id, status=Q, now=TEST_NOW)
    await _worker_sem_reserva(deps, handlers).run_cycle()
    assert (await _job(db_session, velho)).status is JobStatus.COMPLETED
    assert (await _job(db_session, novo)).status is R


@db_test
async def test_job_pausado_sem_etapas_gratuitas_libera_vaga_no_ciclo(
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
) -> None:
    deps = _limita_jobs(deps, 1)
    import_id, empresas = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    pausado = await cria_job(
        db_session, import_id, status=P, seeded=True, options=JobOptions(), now=TEST_NOW
    )
    await poe_itens(
        db_session,
        pausado,
        [empresas[0][0]],
        Step.DOMAIN_PAID,
        status=JobItemStatus.WAITING_BUDGET,
        now=TEST_NOW,
    )
    novo = await cria_job(db_session, import_id, status=Q, now=TEST_NOW)
    await _worker_sem_reserva(deps, handlers).run_cycle()
    job = await _job(db_session, pausado)
    assert job.status is P
    assert job.finished_at is not None
    assert (await _job(db_session, novo)).status is R


@db_test
async def test_job_com_tarefa_em_andamento_nao_finaliza(
    deps: Deps,
    handlers: dict[Step, StepHandler],
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, status=R, seeded=True, now=TEST_NOW)
    import asyncio

    w = _worker(deps, handlers)
    item = None
    async with deps.session_factory() as s:
        empresas = (await cria_lote(s, cnpj_factory, 1, now=TEST_NOW))[1]
        await items_repo.enqueue_items(s, job_id, [empresas[0][0]], Step.REGISTRY, now=TEST_NOW)
        (item,) = await items_repo.claim_items(s, now=TEST_NOW, limit=1, job_id=job_id)
        await s.commit()
    await db_session.execute(
        update(JobItemRow).where(JobItemRow.job_id == job_id).values(status=JobItemStatus.DONE)
    )
    task: asyncio.Task[None] = asyncio.ensure_future(asyncio.sleep(0.05))
    w._tasks[task] = item
    await w.run_cycle()
    assert (await _job(db_session, job_id)).status is R
    await w.drain()
    assert task.done()
    w._tasks.clear()  # tarefa posta à mão, sem o callback de saída
    await w.run_cycle()
    assert (await _job(db_session, job_id)).status is JobStatus.COMPLETED


@db_test
async def test_drain_sem_tarefas_retorna(deps: Deps, handlers: dict[Step, StepHandler]) -> None:
    await _worker(deps, handlers).drain()


@db_test
async def test_options_invalidas_falham_os_itens_e_o_outro_job_segue(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    deps = _com_concorrencia(deps, 5, committed_session_factory)
    async with committed_session_factory() as s:
        import_id, empresas = await cria_lote(s, cnpj_factory, 2, now=TEST_NOW)
        ruim = await cria_job(s, import_id, status=R, seeded=True, now=TEST_NOW)
        await s.execute(
            update(JobRow).where(JobRow.id == ruim).values(options={"search_enabled": "talvez"})
        )
        await poe_itens(s, ruim, [c for c, _ in empresas], Step.REGISTRY, now=TEST_NOW)
        outro = await cria_job(s, import_id, status=R, now=TEST_NOW)
        await s.commit()
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    w = Worker(deps, {Step.REGISTRY: handler}, rng=random.Random(0))
    await w.run_cycle()
    await w.drain()
    itens = await _lê_itens(committed_session_factory, ruim)
    assert [i.status for i in itens] == [JobItemStatus.FAILED] * 2
    assert {i.error_code for i in itens} == {"UNEXPECTED"}
    async with committed_session_factory() as s:
        assert (await _job(s, ruim)).counters["worker.job_errors"] == 1
    assert len(await _lê_itens(committed_session_factory, outro)) == 2


# ---------- reserva em rodízio, concorrência e disparo (T7-24) ----------
# Tarefas de item rodam em paralelo com o teste: usam `committed_session_factory` (conexões reais).

Fabrica = Any


def _com_concorrencia(deps: Deps, n: int, fabrica: Fabrica) -> Deps:
    return replace(
        deps,
        session_factory=fabrica,
        settings=deps.settings.model_copy(update={"max_company_concurrency": n}),
    )


async def _lê_itens(fabrica: Fabrica, job_id: UUID) -> list[JobItemRow]:
    async with fabrica() as s:
        return await _itens(s, job_id)


async def _prepara(
    fabrica: Fabrica,
    cnpj_factory: CnpjFactory,
    empresas_n: int,
    jobs_n: int,
    *,
    por_job: int | None = None,
    vazios: int = 0,
) -> tuple[list[UUID], list[UUID]]:
    """`jobs_n` jobs `RUNNING` semeados (mais `vazios` sem itens); devolve `(jobs, vazios)`."""
    async with fabrica() as s:
        import_id, empresas = await cria_lote(s, cnpj_factory, empresas_n, now=TEST_NOW)
        ids = [c for c, _ in empresas][:por_job]
        jobs = []
        for _ in range(jobs_n):
            j = await cria_job(s, import_id, seeded=True, now=TEST_NOW)
            await poe_itens(s, j, ids, Step.REGISTRY, now=TEST_NOW)
            jobs.append(j)
        sem_itens = [await cria_job(s, import_id, seeded=True, now=TEST_NOW) for _ in range(vazios)]
        await s.commit()
    return jobs, sem_itens


_FIM = StepResult(outcome=StepOutcome.DONE, next_step=None)


@db_test
async def test_concorrencia_limita_a_reserva_as_vagas(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    deps = _com_concorrencia(deps, 3, committed_session_factory)
    (job,), _ = await _prepara(committed_session_factory, cnpj_factory, 10, 1)
    bloqueio = BlockingHandler(Step.REGISTRY)
    w = Worker(deps, {Step.REGISTRY: bloqueio}, rng=random.Random(0))
    assert await w.run_cycle() == 3
    await asyncio.sleep(0.05)
    itens = await _lê_itens(committed_session_factory, job)
    assert sum(i.status is JobItemStatus.RUNNING for i in itens) == 3
    assert await w.run_cycle() == 0
    assert bloqueio.started == 3
    bloqueio.release.set()
    await w.drain()


@pytest.mark.parametrize("njobs", [2, 3])
@db_test
async def test_rodizio_entre_jobs_com_concorrencia_1(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory, njobs: int
) -> None:
    deps = _com_concorrencia(deps, 1, committed_session_factory)
    jobs, _ = await _prepara(
        committed_session_factory, cnpj_factory, 3, njobs
    )  # 3 itens: ninguém termina no meio
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    w = Worker(deps, {Step.REGISTRY: handler}, rng=random.Random(0))
    for _ in range(2 * njobs):
        assert await w.run_cycle() == 1
        await w.drain()
    # `created_at` é igual (relógio congelado): a ordem de `active_jobs` desempata por `id`
    assert [c.job_id for c in handler.calls] == sorted(jobs) * 2


@db_test
async def test_job_sem_item_reservavel_nao_bloqueia_os_outros(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    deps = _com_concorrencia(deps, 2, committed_session_factory)
    # o job vazio é criado depois do cheio, mas a vez dele vem no rodízio
    (cheio,), (vazio,) = await _prepara(committed_session_factory, cnpj_factory, 3, 1, vazios=1)
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    w = Worker(deps, {Step.REGISTRY: handler}, rng=random.Random(0))
    assert await w.run_cycle() == 2
    await w.drain()
    assert {c.job_id for c in handler.calls} == {cheio}
    assert await _lê_itens(committed_session_factory, vazio) == []


@db_test
async def test_reserva_confirmada_antes_do_handler(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    deps = _com_concorrencia(deps, 1, committed_session_factory)
    await _prepara(committed_session_factory, cnpj_factory, 1, 1)
    vistos: list[JobItemStatus] = []

    class Espiao:
        async def handle(self, ctx: StepContext) -> StepResult:
            async with committed_session_factory() as s:  # sessão nova: só vê o que foi confirmado
                row = await s.get(JobItemRow, ctx.job_item_id)
                assert row is not None
                vistos.append(row.status)
            return _FIM

    w = Worker(deps, {Step.REGISTRY: Espiao()}, rng=random.Random(0))
    await w.run_cycle()
    await w.drain()
    assert vistos == [JobItemStatus.RUNNING]


@db_test
async def test_drain_espera_e_excecao_na_tarefa_nao_derruba_o_ciclo(
    deps: Deps,
    committed_session_factory: Fabrica,
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deps = _com_concorrencia(deps, 2, committed_session_factory)
    await _prepara(committed_session_factory, cnpj_factory, 2, 1)

    async def quebra(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(0.01)
        raise RuntimeError("falha na tarefa")

    monkeypatch.setattr(runner, "run_item", quebra)
    w = Worker(deps, {}, rng=random.Random(0))
    assert await w.run_cycle() == 2
    assert len(w._tasks) == 2
    await w.drain()
    assert w._tasks == {}
    assert await w.run_cycle() == 0  # os itens seguem RUNNING com posse; o ciclo não quebra


@db_test
async def test_remaining_items_limita_o_total_disparado(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    deps = _com_concorrencia(deps, 10, committed_session_factory)
    await _prepara(committed_session_factory, cnpj_factory, 8, 1)
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    w = Worker(deps, {Step.REGISTRY: handler}, rng=random.Random(0))
    w._remaining_items = 3
    total = 0
    for _ in range(4):
        total += await w.run_cycle()
        await w.drain()
    assert total == 3
    assert len(handler.calls) == 3
    assert w._remaining_items == 0


@db_test
async def test_gravacao_quebrada_deixa_item_running_e_reexecuta_apos_a_posse(
    deps: Deps,
    clock: FrozenClock,
    committed_session_factory: Fabrica,
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    deps = _com_concorrencia(deps, 1, committed_session_factory)
    (job,), _ = await _prepara(committed_session_factory, cnpj_factory, 1, 1)
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    w = Worker(deps, {Step.REGISTRY: handler}, rng=random.Random(0))

    async def quebra(*args: Any, **kwargs: Any) -> tuple[bool, bool]:
        raise RuntimeError("banco indisponível")

    with monkeypatch.context() as m:
        m.setattr(executor, "_write_outcome", quebra)
        assert await w.run_cycle() == 1
        await w.drain()
    (item,) = await _lê_itens(committed_session_factory, job)
    assert item.status is JobItemStatus.RUNNING
    assert item.error_code is None
    assert await w.run_cycle() == 0
    clock.advance(421)
    assert await w.run_cycle() == 1
    await w.drain()
    (item,) = await _lê_itens(committed_session_factory, job)
    assert item.status is JobItemStatus.DONE
    assert len(handler.calls) == 2


def test_todo_counter_dos_modulos_do_worker_esta_em_counter_keys() -> None:
    import app.worker as pacote

    achados: set[str] = set()
    for info in pkgutil.iter_modules(pacote.__path__):
        mod = importlib.import_module(f"app.worker.{info.name}")
        achados |= {
            v for k, v in vars(mod).items() if k.startswith("COUNTER_") and isinstance(v, str)
        }
    assert achados
    assert achados <= COUNTER_KEYS


# ---------- desligamento gracioso (R22) ----------


async def _espera_handler(handler: BlockingHandler, n: int) -> None:
    async with asyncio.timeout(5):
        while handler.started < n:  # noqa: ASYNC110
            await asyncio.sleep(0)


async def _worker_preso(
    deps: Deps,
    fabrica: Fabrica,
    cnpj_factory: CnpjFactory,
    *,
    attempt_count: int = 0,
    **kw: Any,
) -> tuple[Worker, BlockingHandler, UUID]:
    deps = _com_concorrencia(deps, 1, fabrica)
    async with fabrica() as s:
        import_id, empresas = await cria_lote(s, cnpj_factory, 1, now=TEST_NOW)
        job = await cria_job(s, import_id, seeded=True, now=TEST_NOW)
        await poe_itens(
            s,
            job,
            [c for c, _ in empresas],
            Step.REGISTRY,
            attempt_count=attempt_count,
            now=TEST_NOW,
        )
        await s.commit()
    handler = BlockingHandler(Step.REGISTRY, default=_FIM)
    w = Worker(deps, {Step.REGISTRY: handler}, rng=random.Random(0), **kw)
    assert await w.run_cycle() == 1
    await _espera_handler(handler, 1)
    return w, handler, job


@db_test
async def test_shutdown_para_de_reservar_e_espera_as_tarefas_em_andamento(
    deps: Deps, clock: FrozenClock, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    w, handler, job = await _worker_preso(deps, committed_session_factory, cnpj_factory)
    w.request_shutdown()
    assert await w.run_cycle() == 0
    assert w.last_cycle_seeded is False
    tarefa = asyncio.create_task(w.shutdown())
    await asyncio.sleep(0.01)
    assert not tarefa.done()  # ainda dentro do prazo
    handler.release.set()
    await asyncio.wait_for(tarefa, 5)
    (item,) = await _lê_itens(committed_session_factory, job)
    assert item.status is JobItemStatus.DONE
    assert clock.slept == []


@pytest.mark.parametrize("iniciais", [0, 2])
@db_test
async def test_prazo_esgotado_devolve_o_item_com_a_tentativa(
    iniciais: int,
    deps: Deps,
    clock: FrozenClock,
    committed_session_factory: Fabrica,
    cnpj_factory: CnpjFactory,
) -> None:
    w, _, job = await _worker_preso(
        deps,
        committed_session_factory,
        cnpj_factory,
        attempt_count=iniciais,
        shutdown_grace_seconds=0.01,
    )
    (antes,) = await _lê_itens(committed_session_factory, job)
    assert antes.attempt_count == iniciais + 1
    w.request_shutdown()
    await asyncio.wait_for(w.shutdown(), 5)
    (item,) = await _lê_itens(committed_session_factory, job)
    assert item.status is JobItemStatus.PENDING
    assert item.attempt_count == iniciais
    assert item.locked_until is None
    async with committed_session_factory() as s:
        row = await _job(s, job)
        assert row.status is JobStatus.RUNNING  # estados de job não mudam
    assert w._tasks == {}
    assert clock.slept == []


@db_test
async def test_prazo_esgotado_com_cobranca_aberta_libera_a_reserva(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    fabrica = committed_session_factory
    deps = _com_concorrencia(deps, 1, fabrica)
    deps = monta_deps(deps, fabrica=fabrica, tariffs=load_tariffs(TARIFFS_T7))
    async with fabrica() as s:
        import_id, empresas = await cria_lote(s, cnpj_factory, 1, now=TEST_NOW)
        job = await cria_job(
            s, import_id, seeded=True, options=JobOptions(search_enabled=True), now=TEST_NOW
        )
        await poe_itens(s, job, [c for c, _ in empresas], Step.DOMAIN_PAID, now=TEST_NOW)
        await s.commit()
    handler = ChargingHandler(
        Step.DOMAIN_PAID,
        deps.budget,
        provider="fake-search",
        operation="search",
        hold=asyncio.Event(),
    )
    w = Worker(deps, {Step.DOMAIN_PAID: handler}, rng=random.Random(0), shutdown_grace_seconds=0.01)
    assert await w.run_cycle() == 1
    async with asyncio.timeout(5):
        while handler.paid_calls < 1:  # noqa: ASYNC110
            await asyncio.sleep(0)
    w.request_shutdown()
    await asyncio.wait_for(w.shutdown(), 5)
    async with fabrica() as s:
        row = await _job(s, job)
        assert row.reserved_usd == Decimal(0)
        assert row.spent_usd == Decimal(0)
        usos = list(await s.scalars(select(ProviderUsageRow).where(ProviderUsageRow.job_id == job)))
    assert [(u.units, u.actual_cost_usd) for u in usos] == [(0, Decimal(0))]


@db_test
async def test_shutdown_imediato_nao_espera_o_prazo(
    deps: Deps, clock: FrozenClock, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    w, _, job = await _worker_preso(
        deps, committed_session_factory, cnpj_factory, shutdown_grace_seconds=30
    )
    w.request_shutdown()
    w.request_shutdown(immediate=True)
    inicio = time.perf_counter()
    await asyncio.wait_for(w.shutdown(), 5)
    assert time.perf_counter() - inicio < 1
    (item,) = await _lê_itens(committed_session_factory, job)
    assert item.status is JobItemStatus.PENDING
    assert item.attempt_count == 0
    assert clock.slept == []


@db_test
async def test_shutdown_sem_tarefas_retorna(
    deps: Deps, clock: FrozenClock, committed_session_factory: Fabrica
) -> None:
    w = Worker(_com_concorrencia(deps, 1, committed_session_factory), {})
    w.request_shutdown()
    await asyncio.wait_for(w.shutdown(), 1)
    assert clock.slept == []


# ---------- run_until_idle, run_worker e fábricas (T7-28; R22, R23; D3) ----------


async def _job_com_itens(
    db: AsyncSession, cnpj_factory: CnpjFactory, n: int, **kw: Any
) -> tuple[UUID, list[UUID]]:
    import_id, empresas = await cria_lote(db, cnpj_factory, n, now=TEST_NOW)
    job = await cria_job(db, import_id, seeded=True, now=TEST_NOW)
    ids = [c for c, _ in empresas]
    await poe_itens(db, job, ids, Step.REGISTRY, now=TEST_NOW, **kw)
    return job, ids


@db_test
async def test_run_until_idle_devolve_os_itens_executados(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    job, _ = await _job_com_itens(db_session, cnpj_factory, 3)
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    assert await runner.run_until_idle(deps, {Step.REGISTRY: handler}) == 3
    assert handler.executions() == 3
    assert {i.status for i in await _itens(db_session, job)} == {JobItemStatus.DONE}
    assert (await _job(db_session, job)).status is JobStatus.COMPLETED


@db_test
async def test_run_until_idle_max_items_para_no_teto(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    job, _ = await _job_com_itens(db_session, cnpj_factory, 5)
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    assert await runner.run_until_idle(deps, {Step.REGISTRY: handler}, max_items=3) == 3
    itens = await _itens(db_session, job)
    assert sum(i.status is JobItemStatus.DONE for i in itens) == 3
    assert sum(i.status is JobItemStatus.PENDING for i in itens) == 2


@db_test
async def test_run_until_idle_fila_vazia_devolve_zero(deps: Deps) -> None:
    assert await runner.run_until_idle(deps, {}) == 0


@db_test
async def test_run_until_idle_item_agendado_no_futuro_nao_prende(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    job, _ = await _job_com_itens(
        db_session, cnpj_factory, 1, next_retry_at=TEST_NOW + timedelta(hours=1)
    )
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    assert await asyncio.wait_for(runner.run_until_idle(deps, {Step.REGISTRY: handler}), 5) == 0
    (item,) = await _itens(db_session, job)
    assert item.status is JobItemStatus.PENDING
    assert handler.executions() == 0


@db_test
async def test_run_until_idle_cancelado_devolve_o_item_e_propaga(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    """D3: o cancelamento de fora devolve a tentativa (R22) e o `CancelledError` sobe."""
    deps = _com_concorrencia(deps, 1, committed_session_factory)
    async with committed_session_factory() as s:
        job, _ = await _job_com_itens(s, cnpj_factory, 1)
        await s.commit()
    handler = BlockingHandler(Step.REGISTRY, default=_FIM)
    tarefa = asyncio.create_task(runner.run_until_idle(deps, {Step.REGISTRY: handler}))
    await _espera_handler(handler, 1)
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(tarefa, 5)
    (item,) = await _lê_itens(committed_session_factory, job)
    assert item.status is JobItemStatus.PENDING
    assert item.attempt_count == 0
    assert item.locked_until is None


def test_runner_nao_chama_asyncio_sleep() -> None:
    """Spec 07 §6: o Worker nunca chama `asyncio.sleep` (só `timeout` e `wait`)."""
    texto = (Path(__file__).resolve().parents[3] / "app/worker/runner.py").read_text()
    assert "asyncio.sleep" not in texto


@db_test
async def test_drain_e_shutdown_deixam_tasks_vazio(
    deps: Deps, committed_session_factory: Fabrica, cnpj_factory: CnpjFactory
) -> None:
    w, handler, _ = await _worker_preso(deps, committed_session_factory, cnpj_factory)
    handler.release.set()
    await asyncio.wait_for(w.drain(), 5)
    assert w._tasks == {}
    w2, _, _ = await _worker_preso(
        deps, committed_session_factory, cnpj_factory, shutdown_grace_seconds=0.01
    )
    w2.request_shutdown()
    await asyncio.wait_for(w2.shutdown(), 5)
    assert w2._tasks == {}


async def _run_worker_preso(
    deps: Deps, fabrica: Fabrica, cnpj_factory: CnpjFactory
) -> tuple[asyncio.Task[None], asyncio.Event, UUID]:
    deps = _com_concorrencia(deps, 1, fabrica)
    async with fabrica() as s:
        job, _ = await _job_com_itens(s, cnpj_factory, 1)
        await s.commit()
    handler = BlockingHandler(Step.REGISTRY, default=_FIM)
    stop = asyncio.Event()
    tarefa = asyncio.create_task(runner.run_worker(deps, {Step.REGISTRY: handler}, stop=stop))
    await _espera_handler(handler, 1)
    return tarefa, stop, job


@pytest.mark.parametrize("acionar_stop", [True, False])
@db_test
async def test_run_worker_segundo_sinal_devolve_o_item_e_propaga(
    acionar_stop: bool,
    deps: Deps,
    committed_session_factory: Fabrica,
    cnpj_factory: CnpjFactory,
) -> None:
    """R22: stop e depois cancelamento (ou só cancelamento) devolvem a tentativa e propagam."""
    tarefa, stop, job = await _run_worker_preso(deps, committed_session_factory, cnpj_factory)
    if acionar_stop:
        stop.set()
        for _ in range(5):
            await asyncio.sleep(0)
        assert not tarefa.done()  # esperando o prazo de graça
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(tarefa, 5)
    (item,) = await _lê_itens(committed_session_factory, job)
    assert item.status is JobItemStatus.PENDING
    assert item.attempt_count == 0
    assert item.locked_until is None


@db_test
async def test_run_worker_fila_vazia_retorna_ao_acionar_stop(
    deps: Deps, clock: FrozenClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(constants, "WORKER_IDLE_SLEEP_SECONDS", 30.0)
    stop = asyncio.Event()
    tarefa = asyncio.create_task(runner.run_worker(deps, {}, stop=stop))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not tarefa.done()
    stop.set()
    await asyncio.wait_for(tarefa, 5)
    assert clock.slept == []


@db_test
async def test_run_worker_com_stop_ja_acionado_liquida_orfas_e_nao_reserva(
    deps: Deps,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    clock: FrozenClock,
) -> None:
    from app.repositories import provider_usage as usage_repo
    from app.repositories.types import ProviderUsageCreate

    job, _ = await _job_com_itens(db_session, cnpj_factory, 1)
    await db_session.execute(
        update(JobRow).where(JobRow.id == job).values(reserved_usd=Decimal("0.005"))
    )
    await usage_repo.record_usage(
        db_session,
        ProviderUsageCreate(
            job_id=job,
            provider="brave",
            operation="search",
            units=1,
            estimated_cost_usd=Decimal("0.005"),
        ),
        now=TEST_NOW,
    )
    await db_session.flush()
    handler = ScriptedHandler(Step.REGISTRY, default=_FIM)
    stop = asyncio.Event()
    stop.set()
    await runner.run_worker(deps, {Step.REGISTRY: handler}, stop=stop)
    row = await _job(db_session, job)
    assert row.reserved_usd == 0  # reserva órfã liquidada na partida
    assert handler.executions() == 0
    (item,) = await _itens(db_session, job)
    assert item.status is JobItemStatus.PENDING
    assert clock.slept == []


@db_test
async def test_run_worker_sobrevive_a_erro_de_ciclo(
    deps: Deps,
    log_lines: list[str],
    clock: FrozenClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.exc import OperationalError

    monkeypatch.setattr(constants, "WORKER_IDLE_SLEEP_SECONDS", 0.01)
    stop = asyncio.Event()
    chamadas: list[int] = []

    async def ciclo(self: Worker) -> int:
        chamadas.append(1)
        if len(chamadas) == 1:
            raise OperationalError("SELECT 1", {}, Exception("banco fora"))
        stop.set()
        return 0

    monkeypatch.setattr(Worker, "run_cycle", ciclo)
    await asyncio.wait_for(runner.run_worker(deps, {}, stop=stop), 5)
    assert len(chamadas) == 2
    eventos = [json.loads(line)["event"] for line in log_lines]
    assert "worker.cycle.error" in eventos
    assert clock.slept == []


def test_fabricas_devolvem_as_implementacoes_reais(deps: Deps, clock: FrozenClock) -> None:
    from app.worker.budget import PostgresBudgetGate, build_budget_gate
    from app.worker.limits import InMemoryRateLimits, build_rate_limits

    gate = build_budget_gate(
        deps.settings,
        session_factory=deps.session_factory,
        tariffs=deps.tariffs,
        clock=clock,
    )
    assert isinstance(gate, PostgresBudgetGate)
    limits = build_rate_limits(deps.settings, clock=clock)
    assert isinstance(limits, InMemoryRateLimits)
    assert limits._limit_for("brave") is constants.PROVIDER_LIMITS["brave"]
