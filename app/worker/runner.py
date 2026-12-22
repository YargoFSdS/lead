"""Worker (spec 07 §5 e §6; assinaturas da spec 00 §5.9)."""

from __future__ import annotations

import asyncio
import math
import random
from collections.abc import Mapping
from typing import Any

from app.core.errors import ConfigError
from app.core.logging import get_logger
from app.domain import constants
from app.domain.constants import SEED_PAGE_SIZE
from app.domain.deps import Deps
from app.domain.enums import Step
from app.domain.ports import StepHandler
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories.types import ClaimedItem
from app.worker import admission, seeding
from app.worker.executor import run_item

logger = get_logger(__name__)


async def run_until_idle(
    deps: Deps, handlers: Mapping[Step, StepHandler], *, max_items: int | None = None
) -> int:
    """Roda ciclos até não haver mais o que disparar ou semear (ou até `max_items`).

    Devolve o número de itens executados. Cancelado de fora, devolve os itens em execução à
    fila (R22, com a tentativa devolvida) e relança o cancelamento (D3).
    """
    worker = Worker(deps, handlers)
    worker._remaining_items = max_items
    await worker.start()
    executed = 0
    try:
        while True:
            launched = await worker.run_cycle()
            await worker.drain()
            executed += launched
            if launched == 0 and not worker.last_cycle_seeded:
                break
            if worker._remaining_items is not None and worker._remaining_items <= 0:
                break
    except BaseException:
        worker.request_shutdown(immediate=True)
        await worker.shutdown()
        raise
    return executed


async def _shutdown_immediate_if_cancelled(worker: Worker) -> None:
    """`shutdown()`; um cancelamento durante a espera vira parada imediata (segundo sinal)."""
    try:
        await worker.shutdown()
    except asyncio.CancelledError:
        worker.request_shutdown(immediate=True)
        await worker.shutdown()
        raise


async def run_worker(
    deps: Deps, handlers: Mapping[Step, StepHandler], *, stop: asyncio.Event | None = None
) -> None:
    """Laço do worker: ciclos até `stop` ser acionado; depois, desligamento gracioso (R22)."""
    stop = stop if stop is not None else asyncio.Event()
    worker = Worker(deps, handlers)
    await worker.start()
    stop_task = asyncio.create_task(stop.wait())
    try:
        while not stop.is_set():
            try:
                launched = await worker.run_cycle()
            except Exception as error:  # só o tipo é logado (privacidade)
                logger.error("worker.cycle.error", extra={"exc_type": type(error).__name__})
                launched = 0
            if launched > 0:
                continue
            waiting: set[asyncio.Task[Any]] = {
                stop_task,
                *(t for t in worker._tasks if not t.done()),
            }
            await asyncio.wait(
                waiting,
                timeout=worker._idle_sleep_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
    except asyncio.CancelledError:
        worker.request_shutdown(immediate=True)
        await worker.shutdown()
        raise
    finally:
        stop_task.cancel()
    await _shutdown_immediate_if_cancelled(worker)


class Worker:
    """Worker real da T7 (spec 07 §5). Partida e ciclo sem reserva (T7-23); o resto vem depois."""

    def __init__(
        self,
        deps: Deps,
        handlers: Mapping[Step, StepHandler],
        *,
        rng: random.Random | None = None,
        step_timeout_seconds: float | None = None,
        shutdown_grace_seconds: float | None = None,
        idle_sleep_seconds: float | None = None,
    ) -> None:
        self._deps = deps
        self._handlers = handlers
        self._rng = rng if rng is not None else random.Random()  # noqa: S311  jitter não é criptográfico
        # durações lidas na construção (D7-3); medidas pelo tempo do laço, não pelo Clock
        self._step_timeout_seconds = (
            step_timeout_seconds
            if step_timeout_seconds is not None
            else constants.STEP_TIMEOUT_SECONDS
        )
        self._shutdown_grace_seconds = (
            shutdown_grace_seconds
            if shutdown_grace_seconds is not None
            else constants.SHUTDOWN_GRACE_SECONDS
        )
        self._idle_sleep_seconds = (
            idle_sleep_seconds
            if idle_sleep_seconds is not None
            else constants.WORKER_IDLE_SLEEP_SECONDS
        )
        self._tasks: dict[asyncio.Task[None], ClaimedItem] = {}
        self._remaining_items: int | None = None
        self._stopping = False
        self._immediate = False
        self._rotation = 0  # ponteiro do rodízio entre jobs (R8), só em memória
        self.last_cycle_seeded = False

    async def start(self) -> None:
        """Recuperação de partida (R23): confere as constantes e liquida reservas órfãs."""
        if (
            self._step_timeout_seconds >= constants.JOB_ITEM_LEASE_SECONDS
            or constants.STEP_TIMEOUT_SECONDS >= constants.JOB_ITEM_LEASE_SECONDS
        ):
            raise ConfigError(
                "STEP_TIMEOUT_SECONDS deve ser menor que JOB_ITEM_LEASE_SECONDS",
                error_code="CONFIG_ERROR",
            )
        async with self._deps.session_factory() as session:
            settled = await jobs_repo.settle_orphan_reservations(
                session, now=self._deps.clock.now()
            )
            await session.commit()
        for job_id, amount in settled:
            logger.info("budget.orphan_settled", extra={"job_id": str(job_id), "cost": str(amount)})
        logger.info("worker.start")

    async def run_cycle(self) -> int:
        """Um ciclo (spec 07 §6, com a ordem do plano D1): varre, finaliza, admite, semeia."""
        deps = self._deps
        self.last_cycle_seeded = False
        if self._stopping:  # R22: para de admitir, semear e reservar
            return 0
        await admission.sweep(deps)
        busy = {item.job_id for item in self._tasks.values()}
        for job in await admission.active_jobs(deps):
            try:
                await admission.finish_job(deps, job, busy=job.id in busy)
            except Exception as error:
                await admission.fail_job(deps, job.id, error)
        await admission.admit_jobs(deps)
        for job in await admission.active_jobs(deps):
            if job.seeded_at is not None:
                continue
            try:
                async with deps.session_factory() as session:
                    pending = await items_repo.count_pending(session, job.id, Step.REGISTRY)
                if pending >= SEED_PAGE_SIZE:
                    continue
                self.last_cycle_seeded = True
                await seeding.seed_next_page(deps, job)
            except Exception as error:
                await admission.fail_job(deps, job.id, error)
        return await self._reserve_and_dispatch()

    async def _reserve_and_dispatch(self) -> int:
        """Reserva até `vagas` itens em rodízio entre os jobs ativos; uma tarefa por item."""
        deps = self._deps
        slots = deps.settings.max_company_concurrency - len(self._tasks)
        if self._remaining_items is not None:
            slots = min(slots, self._remaining_items)
        jobs = await admission.active_jobs(deps)
        if slots <= 0 or not jobs:
            return 0
        launched = 0
        empty_turns = 0
        while slots > 0 and empty_turns < len(jobs):
            job = jobs[self._rotation % len(jobs)]
            self._rotation = (self._rotation + 1) % len(jobs)
            ask = min(slots, math.ceil(slots / len(jobs)))
            async with deps.session_factory() as session:
                claimed = await items_repo.claim_items(
                    session, now=deps.clock.now(), limit=ask, job_id=job.id, allow_paid=True
                )
                await session.commit()  # a reserva é confirmada antes de qualquer handler (R4)
            empty_turns = 0 if claimed else empty_turns + 1
            for item in claimed:
                self._launch(item)
            slots -= len(claimed)
            launched += len(claimed)
            if self._remaining_items is not None:
                self._remaining_items -= len(claimed)
        return launched

    def _launch(self, item: ClaimedItem) -> None:
        task = asyncio.create_task(
            run_item(
                self._deps,
                self._handlers,
                item,
                rng=self._rng,
                step_timeout_seconds=self._step_timeout_seconds,
            )
        )
        self._tasks[task] = item
        task.add_done_callback(self._task_done)

    def _forget_done(self) -> None:
        """Descarta do conjunto as tarefas concluídas, sem depender do callback de saída."""
        for task in [t for t in self._tasks if t.done()]:
            self._tasks.pop(task, None)

    def _task_done(self, task: asyncio.Task[None]) -> None:
        item = self._tasks.pop(task, None)
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:  # só o tipo é logado (privacidade)
            logger.error(
                "worker.task_error",
                extra={
                    "job_item_id": str(item.id) if item is not None else None,
                    "exc_type": type(error).__name__,
                },
            )

    async def drain(self) -> None:
        while pending := [t for t in self._tasks if not t.done()]:
            await asyncio.gather(*pending, return_exceptions=True)
        self._forget_done()

    def request_shutdown(self, *, immediate: bool = False) -> None:
        """R22: para de admitir, semear e reservar; `immediate` cancela tudo sem esperar."""
        self._stopping = True
        self._immediate = self._immediate or immediate

    async def shutdown(self) -> None:
        """Desligamento gracioso (R22): espera o prazo, cancela o resto e aguarda a devolução."""
        self._stopping = True
        tasks = [t for t in self._tasks if not t.done()]
        if tasks and not self._immediate:
            _, pending = await asyncio.wait(tasks, timeout=self._shutdown_grace_seconds)
        else:
            pending = set(tasks)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait(pending)  # a devolução do item é rápida (executor, com shield)
        self._forget_done()
        logger.info("worker.stop")
