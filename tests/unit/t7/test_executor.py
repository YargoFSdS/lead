"""Gravação do desfecho de um item (spec 07, R5, R7, R15, R26; T7-21). Banco real, sem rede."""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import random
from collections.abc import Callable
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BudgetExceededError, ProviderTemporaryError
from app.domain.deps import Deps
from app.domain.enums import ImportKind, JobItemStatus, JobStatus, Step, StepOutcome
from app.domain.models import JobOptions, StepContext, StepResult
from app.repositories import companies as companies_repo
from app.repositories import imports as imports_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import JobItemRow, JobRow
from app.repositories.types import ClaimedItem, CompanyUpsert, JobCreate
from app.worker import executor
from app.worker.executor import OutcomePlan, give_back, plan_outcome, record_outcome, run_item
from tests.conftest import TEST_NOW, CnpjFactory

_ROOT = Path(__file__).resolve().parents[3]


class _PgError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


def _setup(
    run: Callable[..., Any],
    deps: Deps,
    cnpj_factory: CnpjFactory,
    *,
    step: Step = Step.REGISTRY,
    status: JobStatus = JobStatus.RUNNING,
    options: JobOptions | None = None,
    extra_paid: int = 0,
) -> tuple[UUID, ClaimedItem]:
    """Job com a empresa do item reservado (`claim_items`) e `extra_paid` itens pagos pendentes."""

    async def _go() -> tuple[UUID, ClaimedItem]:
        async with deps.session_factory() as s:
            import_id, _ = await imports_repo.create_import(
                s,
                kind=ImportKind.COMPANIES,
                filename="t.csv",
                sha256=hashlib.sha256(cnpj_factory.numeric().encode()).hexdigest(),
                now=TEST_NOW,
            )
            data = JobCreate(
                import_id=import_id, options=options or JobOptions(), budget_usd=Decimal("10")
            )
            job_id, _ = await jobs_repo.create_job(s, data, now=TEST_NOW)
            await jobs_repo.set_job_status(s, job_id, JobStatus.RUNNING, now=TEST_NOW)
            ids = []
            for _ in range(1 + extra_paid):
                cid, _ = await companies_repo.upsert_company(
                    s, CompanyUpsert(cnpj=cnpj_factory.numeric(), import_id=import_id), now=TEST_NOW
                )
                ids.append(cid)
            await items_repo.enqueue_items(s, job_id, ids[:1], step, now=TEST_NOW)
            (claimed,) = await items_repo.claim_items(
                s, now=TEST_NOW, limit=1, job_id=job_id, allow_paid=True
            )
            await items_repo.enqueue_items(s, job_id, ids[1:], Step.VALIDATE_PAID, now=TEST_NOW)
            assert claimed.step is step
            if status is not JobStatus.RUNNING:
                await jobs_repo.set_job_status(s, job_id, status, now=TEST_NOW)
            await s.commit()
            return job_id, claimed

    return run(_go())


def _rows(run: Callable[..., Any], db: AsyncSession, job_id: UUID) -> list[JobItemRow]:
    async def _q() -> list[JobItemRow]:
        db.expire_all()
        res = await db.execute(
            select(JobItemRow)
            .where(JobItemRow.job_id == job_id)
            .order_by(JobItemRow.seq)
            .execution_options(populate_existing=True)
        )
        return list(res.scalars())

    return run(_q())


def _job(run: Callable[..., Any], db: AsyncSession, job_id: UUID) -> JobRow:
    async def _q() -> JobRow:
        row = await db.scalar(
            select(JobRow).where(JobRow.id == job_id).execution_options(populate_existing=True)
        )
        assert row is not None
        return row

    return run(_q())


def _events(log_lines: list[str]) -> list[str]:
    return [json.loads(line)["event"] for line in log_lines]


def _plan(item: ClaimedItem, outcome: StepResult | BaseException) -> OutcomePlan:
    return plan_outcome(item, outcome, rng=random.Random(1))


def _done(next_step: Step | None, counters: dict[str, int] | None = None) -> StepResult:
    return StepResult(
        outcome=StepOutcome.DONE, next_step=next_step, counters=counters or {"registry.active": 1}
    )


def test_done_cria_proxima_etapa_e_soma_contadores(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory, log_lines: list[str]
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    run(record_outcome(deps, item, _plan(item, _done(Step.DOMAIN_FREE)), duration_ms=7))
    first, second = _rows(run, db_session, job_id)
    assert (first.status, first.locked_until) == (JobItemStatus.DONE, None)
    assert (second.step, second.status) == (Step.DOMAIN_FREE, JobItemStatus.PENDING)
    assert _job(run, db_session, job_id).counters["registry.active"] == 1
    assert "worker.item.done" in _events(log_lines)
    assert any(json.loads(x).get("duration_ms") == 7 for x in log_lines)


def test_skipped_cria_proxima_etapa(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    result = StepResult(
        outcome=StepOutcome.SKIPPED, next_step=Step.DOMAIN_FREE, counters={"registry.active": 1}
    )
    run(record_outcome(deps, item, _plan(item, result)))
    first, second = _rows(run, db_session, job_id)
    assert first.status is JobItemStatus.SKIPPED
    assert second.status is JobItemStatus.PENDING


def test_done_em_job_cancelado_nao_cria_etapa(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory, status=JobStatus.CANCELLED)
    run(record_outcome(deps, item, _plan(item, _done(Step.DOMAIN_FREE))))
    rows = _rows(run, db_session, job_id)
    assert [r.status for r in rows] == [JobItemStatus.DONE]


def test_done_pago_em_job_pausado_nasce_waiting_budget(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(
        run,
        deps,
        cnpj_factory,
        status=JobStatus.PAUSED_BUDGET,
        options=JobOptions(email_verification_enabled=True),
    )
    run(record_outcome(deps, item, _plan(item, _done(Step.VALIDATE_PAID))))
    _, second = _rows(run, db_session, job_id)
    assert (second.step, second.status) == (Step.VALIDATE_PAID, JobItemStatus.WAITING_BUDGET)


def test_retry_agenda_com_atraso_e_conta(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    plan = _plan(item, ProviderTemporaryError("x", error_code="PROVIDER_TEMPORARY"))
    assert plan.kind == "retry"
    assert plan.retry_delay is not None
    run(record_outcome(deps, item, plan))
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.PENDING
    assert row.next_retry_at == TEST_NOW + timedelta(seconds=plan.retry_delay)
    assert row.error_code == plan.error_code
    assert _job(run, db_session, job_id).counters["worker.retries"] == 1


def test_retry_em_job_cancelado_vira_cancelled(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory, status=JobStatus.CANCELLED)
    run(record_outcome(deps, item, _plan(item, ProviderTemporaryError("x"))))
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.CANCELLED


def test_retry_pago_em_job_pausado_vira_waiting_budget(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(
        run, deps, cnpj_factory, step=Step.VALIDATE_PAID, status=JobStatus.PAUSED_BUDGET
    )
    run(record_outcome(deps, item, _plan(item, ProviderTemporaryError("x"))))
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.WAITING_BUDGET


def test_fail_grava_o_codigo(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    run(record_outcome(deps, item, _plan(item, RuntimeError("boom"))))
    (row,) = _rows(run, db_session, job_id)
    assert (row.status, row.error_code) == (JobItemStatus.FAILED, "UNEXPECTED")


def test_waiting_budget_pausa_o_job_e_estaciona_os_pagos(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory, log_lines: list[str]
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory, step=Step.DOMAIN_PAID, extra_paid=2)
    plan = _plan(item, BudgetExceededError("sem saldo"))
    assert plan.kind == "waiting_budget"
    run(record_outcome(deps, item, plan))
    rows = _rows(run, db_session, job_id)
    assert (rows[0].status, rows[0].error_code) == (
        JobItemStatus.WAITING_BUDGET,
        "BUDGET_EXCEEDED",
    )
    assert rows[0].attempt_count == item.attempt
    assert [r.status for r in rows[1:]] == [JobItemStatus.WAITING_BUDGET] * 2
    job = _job(run, db_session, job_id)
    assert job.status is JobStatus.PAUSED_BUDGET
    assert job.counters["worker.budget_denied"] == 1
    assert "worker.job.paused_budget" in _events(log_lines)


def test_waiting_budget_com_job_ja_pausado_conta_e_estaciona(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(
        run, deps, cnpj_factory, step=Step.DOMAIN_PAID, status=JobStatus.PAUSED_BUDGET, extra_paid=1
    )
    run(record_outcome(deps, item, _plan(item, BudgetExceededError("sem saldo"))))
    rows = _rows(run, db_session, job_id)
    assert [r.status for r in rows] == [JobItemStatus.WAITING_BUDGET] * 2
    job = _job(run, db_session, job_id)
    assert job.status is JobStatus.PAUSED_BUDGET
    assert job.counters["worker.budget_denied"] == 1


def test_waiting_budget_com_job_cancelado_cancela_o_item(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory, log_lines: list[str]
) -> None:
    job_id, item = _setup(
        run, deps, cnpj_factory, step=Step.DOMAIN_PAID, status=JobStatus.CANCELLED, extra_paid=1
    )
    run(record_outcome(deps, item, _plan(item, BudgetExceededError("sem saldo"))))
    rows = _rows(run, db_session, job_id)
    assert rows[0].status is JobItemStatus.CANCELLED
    assert rows[1].status is JobItemStatus.PENDING  # não estaciona item de job cancelado
    job = _job(run, db_session, job_id)
    assert job.status is JobStatus.CANCELLED
    assert "worker.budget_denied" not in job.counters
    assert "worker.lease_lost" not in job.counters
    assert "worker.item.lease_lost" not in _events(log_lines)


def test_posse_perdida_nao_grava_nada(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory, log_lines: list[str]
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)

    async def _steal() -> None:
        async with deps.session_factory() as s:
            await s.execute(
                update(JobItemRow)
                .where(JobItemRow.id == item.id)
                .values(locked_until=item.locked_until + timedelta(seconds=5))
            )
            await s.commit()

    run(_steal())
    run(record_outcome(deps, item, _plan(item, _done(Step.DOMAIN_FREE))))
    rows = _rows(run, db_session, job_id)
    assert len(rows) == 1
    assert rows[0].status is JobItemStatus.RUNNING
    counters = _job(run, db_session, job_id).counters
    assert "registry.active" not in counters
    assert counters["worker.lease_lost"] == 1
    assert "worker.item.lease_lost" in _events(log_lines)


def _flaky_complete(monkeypatch: pytest.MonkeyPatch, errors: list[Exception]) -> list[int]:
    original = items_repo.complete_item
    calls: list[int] = []

    async def flaky(*args: Any, **kwargs: Any) -> bool:
        calls.append(1)
        if errors:
            raise errors.pop(0)
        return await original(*args, **kwargs)

    monkeypatch.setattr(items_repo, "complete_item", flaky)
    return calls


def test_r26_erro_transitorio_repete_ate_gravar(
    deps: Deps,
    db_session: AsyncSession,
    run: Any,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    errors = [DBAPIError("x", {}, _PgError("40P01")) for _ in range(2)]
    calls = _flaky_complete(monkeypatch, errors)
    run(record_outcome(deps, item, _plan(item, _done(None))))
    assert len(calls) == 3
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.DONE
    assert _events(log_lines).count("worker.record_retry") == 2


@pytest.mark.parametrize(
    "errors",
    [
        [DBAPIError("x", {}, _PgError("40001")) for _ in range(3)],
        [RuntimeError("x")],
    ],
)
def test_r26_erro_persistente_deixa_o_item_running(
    deps: Deps,
    db_session: AsyncSession,
    run: Any,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
    monkeypatch: pytest.MonkeyPatch,
    errors: list[Exception],
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    _flaky_complete(monkeypatch, errors)
    run(record_outcome(deps, item, _plan(item, _done(None))))
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.RUNNING
    assert row.locked_until == item.locked_until
    assert row.error_code is None
    assert "worker.record_failed" in _events(log_lines)


def test_executor_nao_le_job_nem_varre_itens() -> None:
    text = (_ROOT / "app/worker/executor.py").read_text()
    assert "get_job" not in text
    assert "cancel_open_items" not in text
    assert executor.record_outcome is record_outcome


# ---------------------------------------------------------------- T7-22: run_item / give_back


class _Handler:
    """Handler falso: devolve `result`, levanta `error` ou fica preso até `release`."""

    def __init__(
        self,
        *,
        result: StepResult | None = None,
        error: BaseException | None = None,
        block: bool = False,
    ) -> None:
        self.result = result or StepResult(outcome=StepOutcome.DONE, next_step=None)
        self.error = error
        self.block = block
        self.calls: list[StepContext] = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def handle(self, ctx: StepContext) -> StepResult:
        self.calls.append(ctx)
        self.started.set()
        if self.block:
            await self.release.wait()
        if self.error is not None:
            raise self.error
        return self.result


def _run_item(
    run: Any, deps: Deps, item: ClaimedItem, handler: _Handler | None, timeout: float = 5.0
) -> None:
    handlers: dict[Step, Any] = {} if handler is None else {item.step: handler}
    run(
        run_item(deps, handlers, item, rng=random.Random(1), step_timeout_seconds=timeout),
    )


def _with_attempt(
    run: Any, db: AsyncSession, deps: Deps, item: ClaimedItem, attempt: int
) -> ClaimedItem:
    async def _go() -> None:
        async with deps.session_factory() as s:
            await s.execute(
                update(JobItemRow).where(JobItemRow.id == item.id).values(attempt_count=attempt)
            )
            await s.commit()

    run(_go())
    return dataclasses.replace(item, attempt=attempt)


def test_handler_recebe_o_contexto_do_item(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    options = JobOptions(search_enabled=True)
    job_id, item = _setup(run, deps, cnpj_factory, options=options)
    handler = _Handler()
    _run_item(run, deps, item, handler)
    (ctx,) = handler.calls
    assert (ctx.job_item_id, ctx.attempt, ctx.job_id) == (item.id, item.attempt, job_id)
    assert (ctx.company_id, ctx.step, ctx.options) == (item.company_id, item.step, options)


def test_handler_done_conclui_o_item(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    _run_item(run, deps, item, _Handler())
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.DONE


def test_sem_handler_falha_com_codigo_proprio(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    _run_item(run, deps, item, None)
    (row,) = _rows(run, db_session, job_id)
    assert (row.status, row.error_code) == (JobItemStatus.FAILED, "WORKER_HANDLER_NOT_REGISTERED")


def test_tempo_da_etapa_agenda_retry_e_conta(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    _run_item(run, deps, item, _Handler(block=True), timeout=0.01)
    (row,) = _rows(run, db_session, job_id)
    assert (row.status, row.error_code) == (JobItemStatus.PENDING, "WORKER_STEP_TIMEOUT")
    assert row.next_retry_at is not None
    counters = _job(run, db_session, job_id).counters
    assert counters["worker.timeouts"] == 1
    assert counters["worker.retries"] == 1


def test_tempo_da_etapa_na_terceira_tentativa_falha_sem_etapa_seguinte(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    item = _with_attempt(run, db_session, deps, item, 3)
    _run_item(run, deps, item, _Handler(block=True), timeout=0.01)
    (row,) = _rows(run, db_session, job_id)
    assert (row.status, row.error_code) == (JobItemStatus.FAILED, "WORKER_STEP_TIMEOUT")


def test_timeout_error_do_handler_nao_e_tempo_da_etapa(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    _run_item(run, deps, item, _Handler(error=TimeoutError("x")))
    (row,) = _rows(run, db_session, job_id)
    assert (row.status, row.error_code) == (JobItemStatus.FAILED, "UNEXPECTED")
    assert "worker.timeouts" not in _job(run, db_session, job_id).counters


def test_cancelled_error_do_handler_sem_cancelar_a_tarefa_e_unexpected(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    _run_item(run, deps, item, _Handler(error=asyncio.CancelledError()))
    (row,) = _rows(run, db_session, job_id)
    assert (row.status, row.error_code) == (JobItemStatus.FAILED, "UNEXPECTED")


def test_excecao_com_dado_pessoal_nao_vai_para_o_log(
    deps: Deps,
    db_session: AsyncSession,
    run: Any,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    _run_item(run, deps, item, _Handler(error=RuntimeError("contato@exemplo.example")))
    (row,) = _rows(run, db_session, job_id)
    assert (row.status, row.error_code) == (JobItemStatus.FAILED, "UNEXPECTED")
    assert all("contato@exemplo.example" not in line for line in log_lines)
    assert any(json.loads(x).get("exc_type") == "RuntimeError" for x in log_lines)


def _cancel_in_flight(run: Any, deps: Deps, item: ClaimedItem, handler: _Handler) -> None:
    async def _go() -> None:
        task = asyncio.create_task(
            run_item(
                deps, {item.step: handler}, item, rng=random.Random(1), step_timeout_seconds=30
            )
        )
        await handler.started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(_go())


@pytest.mark.parametrize("attempt", [1, 3])
def test_cancelamento_devolve_o_item_com_a_tentativa(
    deps: Deps,
    db_session: AsyncSession,
    run: Any,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
    attempt: int,
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory)
    item = _with_attempt(run, db_session, deps, item, attempt)
    _cancel_in_flight(run, deps, item, _Handler(block=True))
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.PENDING
    assert row.attempt_count == attempt - 1
    assert (row.locked_until, row.error_code) == (None, None)
    assert "worker.item.released_on_shutdown" in _events(log_lines)


def test_cancelamento_em_job_cancelado_cancela_o_item(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(run, deps, cnpj_factory, status=JobStatus.CANCELLED)
    _cancel_in_flight(run, deps, item, _Handler(block=True))
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.CANCELLED


def test_cancelamento_de_item_pago_em_job_pausado_estaciona(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    job_id, item = _setup(
        run,
        deps,
        cnpj_factory,
        step=Step.VALIDATE_PAID,
        status=JobStatus.PAUSED_BUDGET,
        options=JobOptions(email_verification_enabled=True),
    )
    _cancel_in_flight(run, deps, item, _Handler(block=True))
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.WAITING_BUDGET


def test_job_cancelado_apos_a_reserva_ainda_chama_o_handler(
    deps: Deps, db_session: AsyncSession, run: Any, cnpj_factory: CnpjFactory
) -> None:
    _, item = _setup(run, deps, cnpj_factory, status=JobStatus.CANCELLED)
    handler = _Handler()
    _run_item(run, deps, item, handler)
    assert len(handler.calls) == 1


def test_give_back_nao_levanta_quando_o_repositorio_falha(
    deps: Deps,
    run: Any,
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
    log_lines: list[str],
) -> None:
    _, item = _setup(run, deps, cnpj_factory)

    async def _boom(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("contato@exemplo.example")

    monkeypatch.setattr(items_repo, "schedule_retry", _boom)
    run(give_back(deps, item))
    assert "worker.give_back_failed" in _events(log_lines)
    assert any(json.loads(x).get("exc_type") == "RuntimeError" for x in log_lines)
    assert all("contato@exemplo.example" not in line for line in log_lines)


def _lenta(
    monkeypatch: pytest.MonkeyPatch, nome: str, dentro: asyncio.Event, liberar: asyncio.Event
) -> None:
    original = getattr(items_repo, nome)

    async def _espera(*args: Any, **kwargs: Any) -> Any:
        dentro.set()
        await liberar.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(items_repo, nome, _espera)


def test_dois_cancelamentos_durante_a_devolucao_nao_a_interrompem(
    deps: Deps,
    db_session: AsyncSession,
    run: Any,
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R22: o segundo sinal não interrompe `give_back` (shield em laço)."""
    job_id, item = _setup(run, deps, cnpj_factory)
    dentro, liberar = asyncio.Event(), asyncio.Event()
    _lenta(monkeypatch, "schedule_retry", dentro, liberar)
    handler = _Handler(block=True)

    async def _go() -> None:
        task = asyncio.create_task(
            run_item(
                deps, {item.step: handler}, item, rng=random.Random(1), step_timeout_seconds=30
            )
        )
        await handler.started.wait()
        task.cancel()
        await dentro.wait()
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        liberar.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(_go())
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.PENDING
    assert row.attempt_count == 0


def test_cancelamento_durante_a_gravacao_do_desfecho_nao_deixa_o_item_running(
    deps: Deps,
    db_session: AsyncSession,
    run: Any,
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R5, R22: cancelar no fim do prazo não perde o desfecho já decidido (shield)."""
    job_id, item = _setup(run, deps, cnpj_factory)
    dentro, liberar = asyncio.Event(), asyncio.Event()
    _lenta(monkeypatch, "complete_item", dentro, liberar)

    async def _go() -> None:
        task = asyncio.create_task(
            run_item(
                deps, {item.step: _Handler()}, item, rng=random.Random(1), step_timeout_seconds=30
            )
        )
        await dentro.wait()
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        liberar.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    run(_go())
    (row,) = _rows(run, db_session, job_id)
    assert row.status is JobItemStatus.DONE
