"""Dublês e fixtures da T7 (plano T7-01)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from app.core.errors import ProviderTemporaryError, TariffNotFoundError
from app.core.tariffs import load_tariffs
from app.domain.enums import JobStatus, Step, StepOutcome
from app.domain.models import JobOptions, StepContext, StepResult
from app.domain.pipeline import DEFAULT_NEXT
from tests.fixtures.t7.handlers import BlockingHandler, Medidor, ScriptedHandler
from tests.fixtures.t7.sessions import SerialSessionFactory

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "t7"
DIA = date(2026, 12, 21)


def _ctx(step: Step, company_id: Any = None, attempt: int = 1) -> StepContext:
    return StepContext(
        job_id=uuid4(),
        job_item_id=uuid4(),
        company_id=company_id or uuid4(),
        step=step,
        options=JobOptions(),
        attempt=attempt,
    )


def test_tarifas_do_dia_21() -> None:
    t = load_tariffs(FIX / "tariffs.toml")
    assert t.unit_cost("fake-search", "search", DIA) == Decimal("0.0050")
    assert t.unit_cost("brave", "search", DIA) == Decimal("0.0050")
    assert t.unit_cost("openai", "match", DIA) == Decimal("0.0010")
    assert t.unit_cost("millionverifier", "verify", DIA) == Decimal("0.0039")
    assert t.unit_cost("fake-verifier", "verify", DIA) == Decimal("0.0039")
    assert t.unit_cost("fake", "search", DIA) == 0


def test_tarifas_do_dia_22_e_provedor_sem_tarifa() -> None:
    t = load_tariffs(FIX / "tariffs.toml")
    assert t.unit_cost("fake-search", "search", date(2026, 12, 22)) == Decimal("0.0030")
    with pytest.raises(TariffNotFoundError):
        t.unit_cost("provedor-sem-tarifa", "search", DIA)


def test_tarifas_sem_brave() -> None:
    cheia = load_tariffs(FIX / "tariffs.toml")
    sem = load_tariffs(FIX / "tariffs_sem_brave.toml")
    with pytest.raises(TariffNotFoundError):
        sem.unit_cost("brave", "search", DIA)
    for provider, op in [
        ("fake-search", "search"),
        ("openai", "match"),
        ("millionverifier", "verify"),
        ("fake-verifier", "verify"),
        ("fake", "search"),
    ]:
        assert sem.unit_cost(provider, op, DIA) == cheia.unit_cost(provider, op, DIA)


async def test_roteiro_levanta_e_depois_devolve() -> None:
    h = ScriptedHandler(Step.REGISTRY)
    empresa = uuid4()
    ok = StepResult(outcome=StepOutcome.DONE)
    h.script(ProviderTemporaryError(), ok)
    with pytest.raises(ProviderTemporaryError):
        await h.handle(_ctx(Step.REGISTRY, empresa, 1))
    assert await h.handle(_ctx(Step.REGISTRY, empresa, 2)) is ok
    assert await h.handle(_ctx(Step.REGISTRY, empresa, 3)) is ok  # o último se repete
    assert h.executions(empresa) == 3
    assert h.executions(uuid4()) == 0
    assert h.executions() == 3


async def test_sem_roteiro_devolve_done_com_proxima_etapa_padrao() -> None:
    for step in (Step.REGISTRY, Step.DOMAIN_FREE):
        result = await ScriptedHandler(step).handle(_ctx(step))
        assert result.outcome is StepOutcome.DONE
        assert result.next_step is DEFAULT_NEXT[step]


async def test_roteiro_por_empresa() -> None:
    h = ScriptedHandler(Step.REGISTRY)
    a, b = uuid4(), uuid4()
    erro = ProviderTemporaryError()
    h.script(erro, company_id=a)
    with pytest.raises(ProviderTemporaryError):
        await h.handle(_ctx(Step.REGISTRY, a))
    assert (await h.handle(_ctx(Step.REGISTRY, b))).outcome is StepOutcome.DONE


async def test_medidor_simultaneidade_total() -> None:
    medidor = Medidor()
    h = ScriptedHandler(Step.REGISTRY, medidor=medidor)
    await asyncio.gather(h.handle(_ctx(Step.REGISTRY)), h.handle(_ctx(Step.REGISTRY)))
    assert medidor.max_total == 2
    assert medidor.max_por_empresa == 1
    assert len(medidor.inicios) == len(medidor.terminos) == 2


async def test_medidor_simultaneidade_por_empresa() -> None:
    medidor = Medidor()
    empresa = uuid4()
    a = ScriptedHandler(Step.REGISTRY, medidor=medidor)
    b = ScriptedHandler(Step.DOMAIN_FREE, medidor=medidor)
    await asyncio.gather(
        a.handle(_ctx(Step.REGISTRY, empresa)), b.handle(_ctx(Step.DOMAIN_FREE, empresa))
    )
    assert medidor.max_por_empresa == 2


async def test_blocking_handler_segura_ate_release() -> None:
    h = BlockingHandler(Step.REGISTRY)
    task = asyncio.create_task(h.handle(_ctx(Step.REGISTRY)))
    for _ in range(10):
        await asyncio.sleep(0)
    assert not task.done()
    assert h.started == 1
    h.release.set()
    assert (await task).outcome is StepOutcome.DONE


async def test_blocking_handler_empresa_fora_de_only_nao_fica_presa() -> None:
    presa, livre = uuid4(), uuid4()
    h = BlockingHandler(Step.REGISTRY, only={presa})
    assert (await h.handle(_ctx(Step.REGISTRY, livre))).outcome is StepOutcome.DONE
    assert h.started == 0
    task = asyncio.create_task(h.handle(_ctx(Step.REGISTRY, presa)))
    for _ in range(10):
        await asyncio.sleep(0)
    assert not task.done()
    assert h.started == 1
    h.release.set()
    await task


class _FabricaFalsa:
    def __init__(self) -> None:
        self.dentro = 0
        self.max_dentro = 0

    @asynccontextmanager
    async def __call__(self) -> Any:
        self.dentro += 1
        self.max_dentro = max(self.max_dentro, self.dentro)
        try:
            await asyncio.sleep(0)
            yield object()
        finally:
            self.dentro -= 1


async def test_sessao_serial_nunca_sobrepoe() -> None:
    inner = _FabricaFalsa()
    fabrica = SerialSessionFactory(inner)

    async def uso() -> None:
        async with fabrica():
            await asyncio.sleep(0)

    await asyncio.gather(*(uso() for _ in range(5)))
    assert inner.max_dentro == 1


async def test_sessao_serial_solta_a_trava_quando_o_bloco_levanta() -> None:
    fabrica = SerialSessionFactory(_FabricaFalsa())
    with pytest.raises(RuntimeError):
        async with fabrica():
            raise RuntimeError("falha")
    async with asyncio.timeout(1), fabrica():
        pass


def test_stubs_de_producao_levantam_not_implemented() -> None:
    import random

    from app.worker import admission, budget, executor, job_state, limits, retry, runner, seeding

    def chama(simbolo: str, fn: Any, *args: Any, **kw: Any) -> None:
        async def _roda() -> None:
            result = fn(*args, **kw)
            if asyncio.iscoroutine(result):
                await result

        with pytest.raises(NotImplementedError, match=f"^T7: {simbolo}$"):
            asyncio.run(_roda())

    chama(
        "compute_retry_delay",
        retry.compute_retry_delay,
        1,
        base=2.0,
        cap=300.0,
        retry_after=None,
        retry_after_cap=3600.0,
        rng=random.Random(0),
    )
    chama("seed_next_page", seeding.seed_next_page, None, None)
    chama("plan_outcome", executor.plan_outcome, None, None, rng=random.Random(0))
    chama(
        "run_item",
        executor.run_item,
        None,
        {},
        None,
        rng=random.Random(0),
        step_timeout_seconds=1.0,
    )
    for nome in ("sweep", "admit_jobs", "active_jobs"):
        chama(nome, getattr(admission, nome), None)
    chama("finish_job", admission.finish_job, None, None, busy=False)
    chama("fail_job", admission.fail_job, None, None, RuntimeError())
    chama("can_transition", job_state.can_transition, JobStatus.QUEUED, JobStatus.RUNNING)
    chama("allowed_sources", job_state.allowed_sources, JobStatus.RUNNING)
    assert job_state.ALLOWED_TRANSITIONS == {}

    gate = budget.PostgresBudgetGate(session_factory=None, tariffs=None, clock=None)  # type: ignore[arg-type]
    chama("PostgresBudgetGate.charge", gate.charge, job_id=None, provider="x", operation="search")
    chama("PostgresBudgetGate.remaining", gate.remaining, uuid4())

    lim = limits.InMemoryRateLimits(clock=None)  # type: ignore[arg-type]
    chama("InMemoryRateLimits.host", lim.host, "h")
    chama("InMemoryRateLimits.provider", lim.provider, "p")
    chama("InMemoryRateLimits.exclusive", lim.exclusive, "k")
    chama("InMemoryRateLimits.defer_provider", lim.defer_provider, "p", 1.0)

    w = runner.Worker(None, {})  # type: ignore[arg-type]
    chama("Worker.start", w.start)
    chama("Worker.run_cycle", w.run_cycle)
    chama("Worker.drain", w.drain)
    chama("Worker.request_shutdown", w.request_shutdown)
    chama("Worker.shutdown", w.shutdown)
