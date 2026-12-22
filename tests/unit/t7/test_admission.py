"""Admissão, varreduras, finalização e falha de coordenação (T7-19; spec 07 R2, R15, R16)."""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.deps import Deps
from app.domain.enums import JobItemStatus, JobStatus, Step
from app.repositories import jobs as jobs_repo
from app.repositories.models import JobItemRow, JobRow
from app.worker import admission
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7.lotes import cria_job, cria_lote, poe_itens

Q = JobStatus.QUEUED
R = JobStatus.RUNNING
P = JobStatus.PAUSED_BUDGET
X = JobStatus.CANCELLED
F = JobStatus.FAILED

VENCIDA = TEST_NOW - timedelta(minutes=1)
VALIDA = TEST_NOW + timedelta(minutes=5)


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


async def _cenario(
    db: AsyncSession,
    cnpj_factory: CnpjFactory,
    status: JobStatus,
    estados: list[tuple[Step, JobItemStatus, int]],
    *,
    seeded: bool = True,
    locked: bool = False,
) -> tuple[UUID, list[UUID]]:
    """Job com um item por estado; `locked` dá posse vencida aos itens RUNNING."""
    import_id, empresas = await cria_lote(db, cnpj_factory, len(estados), now=TEST_NOW)
    job_id = await cria_job(db, import_id, status=status, seeded=seeded, now=TEST_NOW)
    for (cid, _), (step, st, tentativas) in zip(empresas, estados, strict=True):
        await poe_itens(
            db,
            job_id,
            [cid],
            step,
            status=st,
            attempt_count=tentativas,
            locked_until=VENCIDA if st is JobItemStatus.RUNNING else None,
            now=TEST_NOW,
        )
    return job_id, [cid for cid, _ in empresas]


async def _marca_job(db: AsyncSession, job_id: UUID, **values: object) -> None:
    await db.execute(update(JobRow).where(JobRow.id == job_id).values(**values))


# ---------- admit_jobs ----------


@db_test
async def test_admit_jobs_admite_os_mais_antigos_ate_o_limite(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    ids = []
    for i in range(3):
        ids.append(
            await cria_job(
                db_session,
                import_id,
                status=Q,
                now=TEST_NOW + timedelta(seconds=i),
            )
        )
        await _marca_job(db_session, ids[-1], created_at=TEST_NOW + timedelta(seconds=i))
    admitidos = await admission.admit_jobs(deps)
    assert admitidos == ids[:2]
    for jid in ids[:2]:
        job = await _job(db_session, jid)
        assert job.status is R
        assert job.started_at == TEST_NOW
    assert (await _job(db_session, ids[2])).status is Q


@db_test
async def test_admit_jobs_pausado_sem_finished_at_ocupa_vaga(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    pausado = await cria_job(db_session, import_id, status=P, now=TEST_NOW)
    fila = await cria_job(db_session, import_id, status=Q, now=TEST_NOW)
    fila2 = await cria_job(db_session, import_id, status=Q, now=TEST_NOW)
    admitidos = await admission.admit_jobs(deps)
    assert len(admitidos) == 1
    assert pausado not in admitidos
    assert set(admitidos) <= {fila, fila2}


@db_test
async def test_admit_jobs_pausado_com_finished_at_nao_ocupa_vaga(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    pausado = await cria_job(db_session, import_id, status=P, now=TEST_NOW)
    await _marca_job(db_session, pausado, finished_at=TEST_NOW)
    for _ in range(3):
        await cria_job(db_session, import_id, status=Q, now=TEST_NOW)
    assert len(await admission.admit_jobs(deps)) == 2


@db_test
async def test_admit_jobs_sem_fila_devolve_vazio(deps: Deps) -> None:
    assert await admission.admit_jobs(deps) == []


@db_test
async def test_admit_jobs_loga_admissao(
    deps: Deps,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    jid = await cria_job(db_session, import_id, status=Q, now=TEST_NOW)
    await admission.admit_jobs(deps)
    eventos = [json.loads(line) for line in log_lines]
    admitido = [e for e in eventos if e["event"] == "worker.job.admitted"]
    assert len(admitido) == 1
    assert admitido[0]["job_id"] == str(jid)


# ---------- active_jobs ----------


@db_test
async def test_active_jobs_lista_running_e_pausado(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1, now=TEST_NOW)
    r = await cria_job(db_session, import_id, status=R, now=TEST_NOW)
    p = await cria_job(db_session, import_id, status=P, now=TEST_NOW)
    await cria_job(db_session, import_id, status=Q, now=TEST_NOW)
    await cria_job(db_session, import_id, status=X, now=TEST_NOW)
    assert {j.id for j in await admission.active_jobs(deps)} == {r, p}


# ---------- finish_job ----------

D = JobItemStatus.DONE
S = JobItemStatus.SKIPPED
FL = JobItemStatus.FAILED
PE = JobItemStatus.PENDING
RU = JobItemStatus.RUNNING
WB = JobItemStatus.WAITING_BUDGET
ST = Step.REGISTRY
PAGA = Step.DOMAIN_PAID


@pytest.mark.parametrize(
    ("estados", "esperado"),
    [
        ([D, S], JobStatus.COMPLETED),
        ([D, FL], JobStatus.COMPLETED_WITH_ERRORS),
        ([D, JobItemStatus.CANCELLED, WB], JobStatus.COMPLETED),
        ([D, PE], R),
        ([D, RU], R),
        ([], JobStatus.COMPLETED),
    ],
)
@db_test
async def test_finish_job_running(
    deps: Deps,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    estados: list[JobItemStatus],
    esperado: JobStatus,
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, R, [(ST, e, 0) for e in estados])
    await admission.finish_job(deps, await _job(db_session, jid), busy=False)
    job = await _job(db_session, jid)
    assert job.status is esperado
    assert (job.finished_at is not None) is (esperado is not R)


@db_test
async def test_finish_job_sem_seeded_at_nao_faz_nada(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, R, [(ST, D, 0)], seeded=False)
    await admission.finish_job(deps, await _job(db_session, jid), busy=False)
    assert (await _job(db_session, jid)).status is R


@db_test
async def test_finish_job_busy_nao_faz_nada(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, R, [(ST, D, 0)])
    await admission.finish_job(deps, await _job(db_session, jid), busy=True)
    assert (await _job(db_session, jid)).status is R


@db_test
async def test_finish_job_loga_status(
    deps: Deps,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, R, [(ST, FL, 0)])
    await admission.finish_job(deps, await _job(db_session, jid), busy=False)
    fim = [e for e in map(json.loads, log_lines) if e["event"] == "worker.job.finished"]
    assert len(fim) == 1
    assert fim[0]["status"] == "COMPLETED_WITH_ERRORS"


@db_test
async def test_finish_job_pausado_grava_finished_at_uma_vez(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, P, [(ST, D, 0), (PAGA, WB, 0)])
    await admission.finish_job(deps, await _job(db_session, jid), busy=False)
    job = await _job(db_session, jid)
    assert job.status is P
    assert job.finished_at == TEST_NOW
    deps.clock.advance(timedelta(minutes=10))  # type: ignore[attr-defined]
    await admission.finish_job(deps, await _job(db_session, jid), busy=False)
    job = await _job(db_session, jid)
    assert job.status is P
    assert job.finished_at == TEST_NOW


@db_test
async def test_finish_job_pausado_com_item_gratuito_pendente(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, P, [(ST, PE, 0), (PAGA, WB, 0)])
    await admission.finish_job(deps, await _job(db_session, jid), busy=False)
    assert (await _job(db_session, jid)).finished_at is None


@db_test
async def test_finish_job_pausado_sem_seeded_at(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, P, [(ST, D, 0)], seeded=False)
    await admission.finish_job(deps, await _job(db_session, jid), busy=False)
    assert (await _job(db_session, jid)).finished_at is None


@db_test
async def test_finish_job_perde_a_corrida_para_o_cancelamento(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, R, [(ST, D, 0)])
    velho = await _job(db_session, jid)  # lido antes do cancelamento
    async with deps.session_factory() as s:
        assert await jobs_repo.set_job_status(s, jid, X, now=TEST_NOW, expected={R})
        await s.commit()
    await admission.finish_job(deps, velho, busy=False)  # não levanta
    assert (await _job(db_session, jid)).status is X


# ---------- sweep ----------


@db_test
async def test_sweep_item_pago_vencido_em_job_pausado_vira_waiting_budget(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, P, [(PAGA, RU, 1)])
    await admission.sweep(deps)
    assert (await _itens(db_session, jid))[0].status is WB


@db_test
async def test_sweep_posse_valida_nao_muda(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    for status in (P, X, F):
        jid, _ = await _cenario(db_session, cnpj_factory, status, [(PAGA, RU, 1)])
        await _marca_itens(db_session, jid, locked_until=VALIDA)
        await admission.sweep(deps)
        assert (await _itens(db_session, jid))[0].status is RU


async def _marca_itens(db: AsyncSession, job_id: UUID, **values: object) -> None:
    await db.execute(update(JobItemRow).where(JobItemRow.job_id == job_id).values(**values))


@pytest.mark.parametrize("status", [X, F])
@db_test
async def test_sweep_item_vencido_em_job_encerrado_vira_cancelled(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory, status: JobStatus
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, status, [(ST, RU, 1)])
    await admission.sweep(deps)
    assert (await _itens(db_session, jid))[0].status is JobItemStatus.CANCELLED


@db_test
async def test_sweep_ordem_tres_tentativas_em_job_pausado(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, P, [(PAGA, RU, 3)])
    await admission.sweep(deps)
    assert (await _itens(db_session, jid))[0].status is WB


@db_test
async def test_sweep_ordem_tres_tentativas_em_job_cancelado(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, X, [(PAGA, RU, 3)])
    await admission.sweep(deps)
    assert (await _itens(db_session, jid))[0].status is JobItemStatus.CANCELLED


@db_test
async def test_sweep_tres_tentativas_em_job_running_falha_e_loga(
    deps: Deps,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, R, [(ST, RU, 3)])
    await admission.sweep(deps)
    item = (await _itens(db_session, jid))[0]
    assert item.status is FL
    assert item.error_code == "WORKER_MAX_ATTEMPTS_EXCEEDED"
    falhas = [e for e in map(json.loads, log_lines) if e["event"] == "worker.item.failed"]
    assert len(falhas) == 1
    assert falhas[0]["step"] == "REGISTRY"
    assert falhas[0]["attempt"] == 3


# ---------- fail_job ----------


@pytest.mark.parametrize("status", [R, P])
@db_test
async def test_fail_job_falha_o_job_e_cancela_itens(
    deps: Deps,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
    status: JobStatus,
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, status, [(ST, PE, 0), (ST, PE, 0)])
    await admission.fail_job(deps, jid, RuntimeError("segredo a@b.com"))
    job = await _job(db_session, jid)
    assert job.status is F
    assert job.finished_at == TEST_NOW
    assert job.counters["worker.job_errors"] == 1
    assert {i.status for i in await _itens(db_session, jid)} == {JobItemStatus.CANCELLED}
    erros = [e for e in map(json.loads, log_lines) if e["event"] == "worker.job.error"]
    assert len(erros) == 1
    assert "segredo" not in json.dumps(erros[0])
    assert "a@b.com" not in json.dumps(erros[0])
    assert erros[0]["error_type"] == "RuntimeError"


@db_test
async def test_fail_job_em_job_ja_cancelado_nao_soma_nem_levanta(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    jid, _ = await _cenario(db_session, cnpj_factory, X, [(ST, D, 0)])
    await admission.fail_job(deps, jid, RuntimeError())
    job = await _job(db_session, jid)
    assert job.status is X
    assert "worker.job_errors" not in job.counters
