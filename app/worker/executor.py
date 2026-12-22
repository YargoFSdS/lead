"""Execução de um item: handler, tempo máximo e desfecho (spec 07, R5, R7, R9 a R11)."""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.core.errors import (
    AppError,
    BudgetExceededError,
    ProviderRateLimitedError,
    ProviderTimeoutError,
    RetryableError,
)
from app.domain.constants import (
    JOB_ITEM_MAX_ATTEMPTS,
    RETRY_AFTER_MAX_SECONDS,
    RETRY_BASE_SECONDS,
    RETRY_MAX_SECONDS,
)
from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, Step, StepOutcome
from app.domain.models import StepResult
from app.domain.pipeline import resolve_next_step
from app.domain.ports import StepHandler
from app.repositories.job_items import ERROR_CODE_RE
from app.repositories.types import ClaimedItem
from app.worker.retry import compute_retry_delay

# Contadores que a T7 escreve (spec 07 R21; catálogo da 00 §10).
COUNTER_RETRIES = "worker.retries"
COUNTER_RATE_LIMITED = "worker.rate_limited"
COUNTER_TIMEOUTS = "worker.timeouts"
COUNTER_BUDGET_DENIED = "worker.budget_denied"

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


async def run_item(
    deps: Deps,
    handlers: Mapping[Step, StepHandler],
    item: ClaimedItem,
    *,
    rng: random.Random,
    step_timeout_seconds: float,
) -> None:
    raise NotImplementedError("T7: run_item")
