"""Ajudantes para rodar o `Worker` nos cenários da T7 (plano T7, "Convenções dos steps").

Todas as funções são síncronas e recebem `run` (o executor do laço único dos testes) como
primeiro argumento.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from app.domain.deps import Deps
from app.domain.enums import JobStatus, Step
from app.worker.admission import admit_jobs
from app.worker.runner import Worker, run_until_idle
from app.worker.seeding import seed_next_page
from tests.acceptance.t7 import _banco
from tests.fixtures.t7.handlers import Medidor

Run = Callable[..., Any]

_MAX_VOLTAS = 50


@dataclass
class T7State:
    """Estado mutável de um cenário da T7."""

    deps: Deps
    handlers: dict[Step, Any]
    medidor: Medidor
    worker: Worker | None = None
    worker_kwargs: dict[str, Any] = field(default_factory=dict)
    jobs: dict[str, UUID] = field(default_factory=dict)
    empresas: dict[str, UUID] = field(default_factory=dict)
    item: Any = None
    claimed: list[Any] = field(default_factory=list)
    error: BaseException | None = None
    antes: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


def novo_worker(run: Run, t7: T7State) -> Worker:
    """Cria o `Worker` do cenário, chama `start()` e o guarda em `t7.worker`."""
    worker = Worker(t7.deps, t7.handlers, rng=random.Random(0), **t7.worker_kwargs)
    run(worker.start())
    t7.worker = worker
    return worker


def _worker(run: Run, t7: T7State) -> Worker:
    return t7.worker if t7.worker is not None else novo_worker(run, t7)


def ciclo(run: Run, t7: T7State) -> int:
    """`run_cycle()` seguido de `drain()`; devolve quantos itens o ciclo disparou."""
    worker = _worker(run, t7)
    disparados = int(run(worker.run_cycle()))
    run(worker.drain())
    return disparados


def ate_ocioso(run: Run, t7: T7State) -> int:
    """Repete ciclos até um devolver 0 sem ter semeado página; devolve o total de itens."""
    if not t7.worker_kwargs and t7.worker is None:
        return int(run(run_until_idle(t7.deps, t7.handlers)))
    total = 0
    for _ in range(10_000):
        n = ciclo(run, t7)
        if n == 0 and not getattr(_worker(run, t7), "last_cycle_seeded", False):
            return total
        total += n
    raise AssertionError("o worker não ficou ocioso")


def _proximo_agendamento(run: Run, t7: T7State, job_id: UUID | None) -> datetime | None:
    """Menor `next_retry_at` futuro entre os itens `PENDING` (do job, se dado)."""
    proximo = run(_banco.proximo_retry(t7.deps.session_factory, t7.deps.clock.now(), job_id=job_id))
    return proximo if isinstance(proximo, datetime) else None


def ate_o_fim(run: Run, t7: T7State, job_id: UUID) -> None:
    """Processa até o job sair de `RUNNING`, avançando o relógio até as novas tentativas."""
    for _ in range(_MAX_VOLTAS):
        ate_ocioso(run, t7)
        if run(_banco.job(t7.deps.session_factory, job_id)).status != JobStatus.RUNNING:
            return
        proximo = _proximo_agendamento(run, t7, job_id)
        if proximo is None:
            return
        t7.deps.clock.set(proximo)
    raise AssertionError(f"o job não terminou em {_MAX_VOLTAS} voltas")


def ate_sem_executaveis(run: Run, t7: T7State) -> None:
    """Como `ate_o_fim`, parando quando não há item executável nem agendado."""
    for _ in range(_MAX_VOLTAS):
        if ate_ocioso(run, t7) == 0:
            proximo = _proximo_agendamento(run, t7, None)
            if proximo is None:
                return
            t7.deps.clock.set(proximo)
    raise AssertionError(f"ainda há itens executáveis depois de {_MAX_VOLTAS} voltas")


def semeia_por_completo(run: Run, t7: T7State, job_id: UUID) -> None:
    """Admite o job e semeia página a página até `seeded_at`, sem executar itens."""
    run(admit_jobs(t7.deps))
    for _ in range(1_000):
        job = run(_banco.job(t7.deps.session_factory, job_id))
        if job.seeded_at is not None:
            return
        run(seed_next_page(t7.deps, job))
    raise AssertionError("a semeadura não terminou")


def espera(run: Run, cond: Callable[[], bool]) -> None:
    """Cede a vez (até 1.000 vezes) até `cond()` ficar verdadeiro."""

    async def _espera() -> None:
        for _ in range(1_000):
            if cond():
                return
            await asyncio.sleep(0)
        raise AssertionError("a condição não ficou verdadeira")

    run(_espera())
