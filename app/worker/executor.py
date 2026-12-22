"""Execução de um item: handler, tempo máximo e desfecho (spec 07, R5, R7, R9 a R11)."""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from app.core.errors import RetryableError
from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, Step
from app.domain.models import StepResult
from app.domain.ports import StepHandler
from app.repositories.types import ClaimedItem


class StepTimeoutError(RetryableError):
    """Estouro do tempo máximo da etapa; nunca sai do pacote."""

    error_code = "WORKER_STEP_TIMEOUT"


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
    raise NotImplementedError("T7: plan_outcome")


async def run_item(
    deps: Deps,
    handlers: Mapping[Step, StepHandler],
    item: ClaimedItem,
    *,
    rng: random.Random,
    step_timeout_seconds: float,
) -> None:
    raise NotImplementedError("T7: run_item")
