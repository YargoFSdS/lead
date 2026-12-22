"""Plano do desfecho de um item (spec 07, R7, R9, R10, R11, R21; T7-16). Função pura, sem banco."""

from __future__ import annotations

import asyncio
import random
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.errors import (
    BudgetExceededError,
    PermanentError,
    ProviderRateLimitedError,
    ProviderTemporaryError,
    ProviderTimeoutError,
    RetryableError,
)
from app.domain.counters import COUNTER_KEYS
from app.domain.enums import JobItemStatus, Step, StepOutcome
from app.domain.models import JobOptions, StepResult
from app.repositories.types import ClaimedItem
from app.worker.executor import OutcomePlan, StepTimeoutError, plan_outcome

ATRASO_PRIMEIRA = (2.0, 4.0)  # R9, base 2, 1ª falha: [2, 4)
ATRASO_SEGUNDA = (4.0, 6.0)  # R9, 2ª falha: [4, 6)


def _item(
    attempt: int = 1,
    *,
    step: Step = Step.REGISTRY,
    options: JobOptions | None = None,
) -> ClaimedItem:
    return ClaimedItem(
        id=uuid4(),
        job_id=uuid4(),
        company_id=uuid4(),
        step=step,
        attempt=attempt,
        options=options if options is not None else JobOptions(),
        locked_until=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
    )


def _plan(
    outcome: StepResult | BaseException,
    attempt: int = 1,
    *,
    options: JobOptions | None = None,
    step: Step = Step.REGISTRY,
) -> OutcomePlan:
    return plan_outcome(_item(attempt, options=options, step=step), outcome, rng=random.Random(0))


def _entre(valor: float | None, limites: tuple[float, float]) -> None:
    assert valor is not None
    assert limites[0] <= valor < limites[1]


# ---------- resultado devolvido pelo handler ----------


def test_done_completa_com_proxima_etapa_e_contadores_do_handler() -> None:
    result = StepResult(
        outcome=StepOutcome.DONE,
        next_step=Step.DOMAIN_FREE,
        counters={"registry.active": 1},
    )
    plan = _plan(result)
    assert plan.kind == "complete"
    assert plan.status is JobItemStatus.DONE
    assert plan.next_step is Step.DOMAIN_FREE
    assert dict(plan.result_counters) == {"registry.active": 1}
    assert dict(plan.worker_counters) == {}
    assert plan.event == "worker.item.done"
    assert plan.error_code is None
    assert plan.retry_delay is None


def test_skipped_completa_com_evento_skipped() -> None:
    plan = _plan(StepResult(outcome=StepOutcome.SKIPPED))
    assert plan.kind == "complete"
    assert plan.status is JobItemStatus.SKIPPED
    assert plan.next_step is None
    assert plan.event == "worker.item.skipped"


@pytest.mark.parametrize(
    ("proposta", "opcoes", "esperada"),
    [
        (Step.DOMAIN_PAID, JobOptions(), Step.VALIDATE_FREE),
        (Step.DOMAIN_PAID, JobOptions(search_enabled=True), Step.DOMAIN_PAID),
        (Step.VALIDATE_PAID, JobOptions(), None),
        (Step.VALIDATE_PAID, JobOptions(email_verification_enabled=True), Step.VALIDATE_PAID),
    ],
)
def test_proxima_etapa_passa_pelo_filtro_de_opcoes(
    proposta: Step, opcoes: JobOptions, esperada: Step | None
) -> None:
    plan = _plan(StepResult(outcome=StepOutcome.DONE, next_step=proposta), options=opcoes)
    assert plan.next_step is esperada


# ---------- orçamento (R15) ----------


def test_orcamento_negado_estaciona_o_item_e_conta_a_negacao() -> None:
    plan = _plan(BudgetExceededError())
    assert plan.kind == "waiting_budget"
    assert plan.status is JobItemStatus.WAITING_BUDGET
    assert plan.next_step is None
    assert plan.retry_delay is None
    assert dict(plan.result_counters) == {}
    assert dict(plan.worker_counters) == {"worker.budget_denied": 1}
    assert plan.event == "worker.item.waiting_budget"


# ---------- erros retentáveis (R9) ----------


@pytest.mark.parametrize(("attempt", "intervalo"), [(1, ATRASO_PRIMEIRA), (2, ATRASO_SEGUNDA)])
def test_erro_temporario_com_tentativa_restante_agenda_retry(
    attempt: int, intervalo: tuple[float, float]
) -> None:
    plan = _plan(ProviderTemporaryError(), attempt)
    assert plan.kind == "retry"
    assert plan.error_code == "PROVIDER_TEMPORARY"
    _entre(plan.retry_delay, intervalo)
    assert dict(plan.worker_counters) == {"worker.retries": 1}
    assert dict(plan.result_counters) == {}
    assert plan.event == "worker.item.retry"


def test_erro_temporario_na_ultima_tentativa_falha_sem_contadores() -> None:
    plan = _plan(ProviderTemporaryError(), attempt=3)
    assert plan.kind == "fail"
    assert plan.status is JobItemStatus.FAILED
    assert plan.error_code == "PROVIDER_TEMPORARY"
    assert plan.retry_delay is None
    assert dict(plan.worker_counters) == {}
    assert plan.event == "worker.item.failed"


def test_limite_de_taxa_usa_retry_after_e_conta_429() -> None:
    plan = _plan(ProviderRateLimitedError("", retry_after_seconds=60))
    assert plan.kind == "retry"
    assert plan.error_code == "PROVIDER_RATE_LIMITED"
    assert plan.retry_delay is not None
    assert plan.retry_delay >= 60
    assert dict(plan.worker_counters) == {"worker.retries": 1, "worker.rate_limited": 1}


def test_limite_de_taxa_na_ultima_tentativa_falha_e_conta_429() -> None:
    plan = _plan(ProviderRateLimitedError("", retry_after_seconds=60), attempt=3)
    assert plan.kind == "fail"
    assert plan.error_code == "PROVIDER_RATE_LIMITED"
    assert dict(plan.worker_counters) == {"worker.rate_limited": 1}


def test_timeout_do_provedor_conta_timeouts() -> None:
    plan = _plan(ProviderTimeoutError())
    assert plan.kind == "retry"
    assert plan.error_code == "PROVIDER_TIMEOUT"
    assert dict(plan.worker_counters) == {"worker.retries": 1, "worker.timeouts": 1}


def test_estouro_da_etapa_e_retentavel_com_codigo_proprio() -> None:
    plan = _plan(StepTimeoutError())
    assert plan.kind == "retry"
    assert plan.error_code == "WORKER_STEP_TIMEOUT"
    assert dict(plan.worker_counters) == {"worker.retries": 1, "worker.timeouts": 1}


@pytest.mark.parametrize("codigo", ["SEARCH_RATE_LIMIT", "FETCH_TIMEOUT"])
def test_retentavel_por_codigo_so_conta_retry(codigo: str) -> None:
    plan = _plan(RetryableError("", error_code=codigo))
    assert plan.kind == "retry"
    assert plan.error_code == codigo
    assert dict(plan.worker_counters) == {"worker.retries": 1}


# ---------- erros definitivos (R10) ----------


def test_erro_permanente_falha_sem_contadores() -> None:
    plan = _plan(PermanentError("", error_code="REGISTRY_RECORD_INVALID"))
    assert plan.kind == "fail"
    assert plan.status is JobItemStatus.FAILED
    assert plan.error_code == "REGISTRY_RECORD_INVALID"
    assert plan.retry_delay is None
    assert dict(plan.worker_counters) == {}


def test_excecao_comum_vira_unexpected_sem_vazar_a_mensagem() -> None:
    plan = _plan(RuntimeError("contato@exemplo.example"))
    assert plan.kind == "fail"
    assert plan.error_code == "UNEXPECTED"
    assert dict(plan.worker_counters) == {}
    assert plan.event == "worker.item.failed"


def test_cancelamento_sem_ser_do_worker_vira_unexpected() -> None:
    plan = _plan(asyncio.CancelledError())
    assert plan.kind == "fail"
    assert plan.error_code == "UNEXPECTED"
    assert dict(plan.worker_counters) == {}


def test_codigo_fora_do_padrao_em_erro_definitivo_vira_invalid_error_code() -> None:
    plan = _plan(PermanentError("", error_code="codigo invalido!"))
    assert plan.kind == "fail"
    assert plan.error_code == "WORKER_INVALID_ERROR_CODE"
    assert dict(plan.worker_counters) == {}


def test_codigo_fora_do_padrao_em_erro_retentavel_continua_retentavel() -> None:
    plan = _plan(RetryableError("", error_code="codigo invalido!"))
    assert plan.kind == "retry"
    assert plan.error_code == "WORKER_INVALID_ERROR_CODE"
    assert dict(plan.worker_counters) == {"worker.retries": 1}


# ---------- invariantes ----------


def test_contadores_do_worker_pertencem_ao_catalogo() -> None:
    desfechos: list[StepResult | BaseException] = [
        StepResult(outcome=StepOutcome.DONE, counters={"registry.active": 1}),
        BudgetExceededError(),
        ProviderRateLimitedError("", retry_after_seconds=1),
        ProviderTimeoutError(),
        StepTimeoutError(),
        RetryableError("", error_code="FETCH_TIMEOUT"),
        PermanentError("", error_code="REGISTRY_RECORD_INVALID"),
        RuntimeError("x"),
    ]
    for attempt in (1, 3):
        for desfecho in desfechos:
            plan = _plan(desfecho, attempt)
            chaves: set[str] = set(plan.worker_counters) | set(plan.result_counters)
            assert chaves <= COUNTER_KEYS
