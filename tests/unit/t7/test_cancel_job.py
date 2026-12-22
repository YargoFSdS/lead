"""`cancel_job` (R12; testes da T7-13 que dependem de banco)."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, JobStatus, Step
from app.repositories.models import JobItemRow, JobRow
from app.worker.job_state import cancel_job
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7.lotes import cria_job, cria_lote, poe_itens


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


async def _status_itens(db: AsyncSession, job_id: UUID) -> list[JobItemStatus]:
    rows = await db.scalars(
        select(JobItemRow.status).where(JobItemRow.job_id == job_id).order_by(JobItemRow.seq)
    )
    return list(rows)


async def _job_running(db: AsyncSession, cnpj_factory: CnpjFactory) -> UUID:
    import_id, empresas = await cria_lote(db, cnpj_factory, 3, now=TEST_NOW)
    job_id = await cria_job(db, import_id, status=JobStatus.RUNNING, now=TEST_NOW)
    ids = [c for c, _ in empresas]
    await poe_itens(db, job_id, ids[:2], Step.REGISTRY, now=TEST_NOW)
    await poe_itens(
        db, job_id, ids[2:], Step.DOMAIN_PAID, status=JobItemStatus.WAITING_BUDGET, now=TEST_NOW
    )
    return job_id


@db_test
async def test_cancela_job_running_e_itens_abertos(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    job_id = await _job_running(db_session, cnpj_factory)
    assert await cancel_job(deps, job_id) is True
    job = await db_session.scalar(
        select(JobRow).where(JobRow.id == job_id).execution_options(populate_existing=True)
    )
    assert job is not None
    assert job.status is JobStatus.CANCELLED
    assert job.finished_at == TEST_NOW
    assert await _status_itens(db_session, job_id) == [
        JobItemStatus.CANCELLED,
        JobItemStatus.CANCELLED,
        JobItemStatus.WAITING_BUDGET,
    ]


@db_test
async def test_job_completed_devolve_false(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, status=JobStatus.COMPLETED, now=TEST_NOW)
    assert await cancel_job(deps, job_id) is False


@db_test
async def test_job_inexistente_devolve_false(deps: Deps) -> None:
    assert await cancel_job(deps, uuid4()) is False


@db_test
async def test_segunda_chamada_devolve_false(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    job_id = await _job_running(db_session, cnpj_factory)
    assert await cancel_job(deps, job_id) is True
    assert await cancel_job(deps, job_id) is False
