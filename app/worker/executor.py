"""Execução de um item: handler, tempo máximo e desfecho (spec 07, R5, R7, R9 a R11)."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Coroutine, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    AppError,
    BudgetExceededError,
    PermanentError,
    ProviderRateLimitedError,
    ProviderTimeoutError,
    RetryableError,
)
from app.core.logging import get_logger
from app.domain.constants import (
    JOB_ITEM_MAX_ATTEMPTS,
    RETRY_AFTER_MAX_SECONDS,
    RETRY_BASE_SECONDS,
    RETRY_MAX_SECONDS,
)
from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, JobStatus, Step, StepOutcome
from app.domain.models import StepContext, StepResult
from app.domain.pipeline import resolve_next_step
from app.domain.ports import StepHandler
from app.repositories import job_items, jobs
from app.repositories.job_items import ERROR_CODE_RE
from app.repositories.types import ClaimedItem
from app.worker.retry import compute_retry_delay

# Contadores que a T7 escreve (spec 07 R21; catálogo da 00 §10).
COUNTER_RETRIES = "worker.retries"
COUNTER_RATE_LIMITED = "worker.rate_limited"
COUNTER_TIMEOUTS = "worker.timeouts"
COUNTER_BUDGET_DENIED = "worker.budget_denied"
COUNTER_LEASE_LOST = "worker.lease_lost"

logger = get_logger(__name__)

_OUTCOME_ATTEMPTS = 3  # R26
_TRANSIENT_SQLSTATES = frozenset({"40P01", "40001"})

# Códigos de erro do worker (spec 00 §5.1.3, item 5).
CODE_STEP_TIMEOUT = "WORKER_STEP_TIMEOUT"
CODE_MAX_ATTEMPTS_EXCEEDED = "WORKER_MAX_ATTEMPTS_EXCEEDED"
CODE_HANDLER_NOT_REGISTERED = "WORKER_HANDLER_NOT_REGISTERED"
CODE_INVALID_ERROR_CODE = "WORKER_INVALID_ERROR_CODE"
CODE_UNEXPECTED = "UNEXPECTED"


class StepTimeoutError(RetryableError):
    """Estouro do tempo máximo da etapa; nunca sai do pacote."""

    error_code = CODE_STEP_TIMEOUT


@dataclass(frozen=True, slots=True)
class OutcomePlan:
    kind: Literal["complete", "retry", "fail", "waiting_budget"]
    status: JobItemStatus | None
    next_step: Step | None
    result_counters: Mapping[str, int]
    worker_counters: Mapping[str, int]
    error_code: str | None
    retry_delay: float | None
    event: str
    error: BaseException | None


def plan_outcome(
    item: ClaimedItem, outcome: StepResult | BaseException, *, rng: random.Random
) -> OutcomePlan:
    """Decide o desfecho de um item (spec 07, §6 "Desfechos de um item"). Função pura."""
    if isinstance(outcome, StepResult):
        return _complete(item, outcome)
    if isinstance(outcome, BudgetExceededError):
        return OutcomePlan(
            kind="waiting_budget",
            status=JobItemStatus.WAITING_BUDGET,
            next_step=None,
            result_counters={},
            worker_counters={COUNTER_BUDGET_DENIED: 1},
            error_code=outcome.code,
            retry_delay=None,
            event="worker.item.waiting_budget",
            error=outcome,
        )
    if isinstance(outcome, AppError):
        return _app_error(item, outcome, rng=rng)
    return _fail(CODE_UNEXPECTED, {}, outcome)


def _complete(item: ClaimedItem, result: StepResult) -> OutcomePlan:
    skipped = result.outcome is StepOutcome.SKIPPED
    return OutcomePlan(
        kind="complete",
        status=JobItemStatus.SKIPPED if skipped else JobItemStatus.DONE,
        next_step=resolve_next_step(result.next_step, item.options),
        result_counters=dict(result.counters),
        worker_counters={},
        error_code=None,
        retry_delay=None,
        event="worker.item.skipped" if skipped else "worker.item.done",
        error=None,
    )


def _app_error(item: ClaimedItem, error: AppError, *, rng: random.Random) -> OutcomePlan:
    code = error.code
    counters: dict[str, int] = {}
    if isinstance(error, ProviderRateLimitedError):
        counters[COUNTER_RATE_LIMITED] = 1
    if isinstance(error, (ProviderTimeoutError, StepTimeoutError)):
        counters[COUNTER_TIMEOUTS] = 1
    if ERROR_CODE_RE.fullmatch(code) is None:
        code = CODE_INVALID_ERROR_CODE

    if not error.retryable or item.attempt >= JOB_ITEM_MAX_ATTEMPTS:
        return _fail(code, counters, error)

    delay = compute_retry_delay(
        item.attempt,
        base=RETRY_BASE_SECONDS,
        cap=RETRY_MAX_SECONDS,
        retry_after=error.retry_after_seconds,
        retry_after_cap=RETRY_AFTER_MAX_SECONDS,
        rng=rng,
    )
    return OutcomePlan(
        kind="retry",
        status=JobItemStatus.PENDING,
        next_step=None,
        result_counters={},
        worker_counters={COUNTER_RETRIES: 1, **counters},
        error_code=code,
        retry_delay=delay,
        event="worker.item.retry",
        error=error,
    )


def _fail(code: str, counters: Mapping[str, int], error: BaseException) -> OutcomePlan:
    return OutcomePlan(
        kind="fail",
        status=JobItemStatus.FAILED,
        next_step=None,
        result_counters={},
        worker_counters=dict(counters),
        error_code=code,
        retry_delay=None,
        event="worker.item.failed",
        error=error,
    )


def _is_transient_db_error(error: Exception) -> bool:
    orig = getattr(error, "orig", None)
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return sqlstate in _TRANSIENT_SQLSTATES


def _required[T](value: T | None) -> T:
    if value is None:
        raise ValueError("plano de desfecho incompleto")
    return value


def _log_fields(item: ClaimedItem, **extra: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "job_id": str(item.job_id),
        "job_item_id": str(item.id),
        "company_id": str(item.company_id),
        "step": item.step.value,
        "attempt": item.attempt,
    }
    fields.update({k: v for k, v in extra.items() if v is not None})
    return fields


async def _shielded(coro: Coroutine[Any, Any, None]) -> None:
    """Roda `coro` até o fim mesmo com cancelamentos; relança o cancelamento ao terminar."""
    task = asyncio.ensure_future(coro)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
            if task.done():
                break
    task.result()
    if cancelled:
        raise asyncio.CancelledError


async def record_outcome(
    deps: Deps, item: ClaimedItem, plan: OutcomePlan, *, duration_ms: int | None = None
) -> None:
    """Grava o desfecho numa transação por tentativa (R5, R7, R15, R26). Nunca levanta.

    A gravação é protegida de cancelamento (como `give_back`): um cancelamento no fim do prazo
    de graça só é relançado depois que o desfecho foi gravado.
    """
    await _shielded(_record_outcome(deps, item, plan, duration_ms))


async def _record_outcome(
    deps: Deps, item: ClaimedItem, plan: OutcomePlan, duration_ms: int | None
) -> None:
    paused = False
    try:
        for attempt in range(1, _OUTCOME_ATTEMPTS + 1):
            try:
                kept, paused = await _write_outcome(deps, item, plan)
                break
            except Exception as error:
                if attempt == _OUTCOME_ATTEMPTS or not _is_transient_db_error(error):
                    raise
                logger.warning("worker.record_retry", extra=_log_fields(item, retry=attempt))
    except Exception as error:
        # sem fail_item: o item continua RUNNING e é reexecutado quando a posse vencer (D7-2)
        logger.error("worker.record_failed", extra=_log_fields(item, exc_type=type(error).__name__))
        return
    if not kept:
        logger.warning("worker.item.lease_lost", extra=_log_fields(item))
        return
    if paused:
        logger.warning("worker.job.paused_budget", extra={"job_id": str(item.job_id)})
    logger.info(
        plan.event,
        extra=_log_fields(item, error_code=plan.error_code, duration_ms=duration_ms),
    )


async def _write_outcome(deps: Deps, item: ClaimedItem, plan: OutcomePlan) -> tuple[bool, bool]:
    """Uma tentativa de gravação; devolve `(posse mantida, job pausado agora)`."""
    now = deps.clock.now()
    paused = False
    async with deps.session_factory() as session:
        if plan.kind == "complete":
            kept = await job_items.complete_item(
                session,
                item,
                status=_required(plan.status),
                now=now,
                next_step=plan.next_step,
                counters=plan.result_counters,
            )
        elif plan.kind == "retry":
            kept = await job_items.schedule_retry(
                session,
                item,
                next_retry_at=now + timedelta(seconds=_required(plan.retry_delay)),
                error_code=plan.error_code,
                now=now,
                counters=plan.worker_counters,
            )
        elif plan.kind == "fail":
            kept = await job_items.fail_item(
                session,
                item,
                error_code=_required(plan.error_code),
                now=now,
                counters=plan.worker_counters,
            )
        else:
            kept = await job_items.mark_waiting_budget(
                session, item, now=now, counters=plan.worker_counters
            )
            if kept:
                paused = await _pause_for_budget(session, item, now)
        if not kept:
            await jobs.increment_counters(session, item.job_id, {COUNTER_LEASE_LOST: 1})
        await session.commit()
    return kept, paused


async def _pause_for_budget(session: AsyncSession, item: ClaimedItem, now: datetime) -> bool:
    """Pausa o job e estaciona os pagos, sem ler o job; devolve se a pausa foi feita agora.

    `park_paid_items(job_id)` não olha o status do job, então só roda com o job pausado:
    o segundo `set_job_status` (`PAUSED_BUDGET` -> `PAUSED_BUDGET`) é a sonda de "já estava".
    """
    paused_now = await jobs.set_job_status(
        session, item.job_id, JobStatus.PAUSED_BUDGET, now=now, expected={JobStatus.RUNNING}
    )
    if paused_now or await jobs.set_job_status(
        session,
        item.job_id,
        JobStatus.PAUSED_BUDGET,
        now=now,
        expected={JobStatus.PAUSED_BUDGET},
    ):
        await job_items.park_paid_items(session, item.job_id, now=now)
    return paused_now


async def give_back(deps: Deps, item: ClaimedItem) -> None:
    """Devolve o item cancelado pelo desligamento, com a tentativa reembolsada (R22, D7-1).

    Nunca levanta: se falhar, a posse vence e o item volta pela expiração (R5).
    """
    try:
        async with deps.session_factory() as session:
            kept = await job_items.schedule_retry(
                session,
                item,
                next_retry_at=None,
                error_code=None,
                now=deps.clock.now(),
                refund_attempt=True,
            )
            if not kept:
                await jobs.increment_counters(session, item.job_id, {COUNTER_LEASE_LOST: 1})
            await session.commit()
    except Exception as error:
        logger.error("worker.give_back_failed", extra=_log_fields(item), exc_info=error)
        return
    if kept:
        logger.info("worker.item.released_on_shutdown", extra=_log_fields(item))
    else:
        logger.warning("worker.item.lease_lost", extra=_log_fields(item))


async def _give_back_shielded(deps: Deps, item: ClaimedItem) -> None:
    """Espera a devolução terminar mesmo que o `await` seja cancelado de novo."""
    try:
        await _shielded(give_back(deps, item))
    except asyncio.CancelledError:
        return  # o chamador relança o cancelamento


async def run_item(
    deps: Deps,
    handlers: Mapping[Step, StepHandler],
    item: ClaimedItem,
    *,
    rng: random.Random,
    step_timeout_seconds: float,
) -> None:
    """Executa o handler da etapa sob o tempo máximo e grava o desfecho (R5, R10, R22)."""
    started = deps.clock.monotonic()
    handler = handlers.get(item.step)
    outcome: StepResult | BaseException
    if handler is None:
        outcome = PermanentError("sem handler", error_code=CODE_HANDLER_NOT_REGISTERED)
    else:
        ctx = StepContext(
            job_id=item.job_id,
            job_item_id=item.id,
            company_id=item.company_id,
            step=item.step,
            options=item.options,
            attempt=item.attempt,
        )
        try:
            async with asyncio.timeout(step_timeout_seconds) as deadline:
                outcome = await handler.handle(ctx)
        except TimeoutError as error:
            outcome = StepTimeoutError("tempo máximo da etapa") if deadline.expired() else error
        except asyncio.CancelledError as cancelled:
            task = asyncio.current_task()
            if task is not None and task.cancelling() > 0:
                await _give_back_shielded(deps, item)
                raise
            outcome = cancelled
        except Exception as error:
            outcome = error
    if isinstance(outcome, BaseException):
        logger.warning(
            "worker.handler_error",
            extra=_log_fields(item, exc_type=type(outcome).__name__),
            exc_info=outcome,
        )
    plan = plan_outcome(item, outcome, rng=rng)
    duration_ms = int((deps.clock.monotonic() - started) * 1000)
    await record_outcome(deps, item, plan, duration_ms=duration_ms)
