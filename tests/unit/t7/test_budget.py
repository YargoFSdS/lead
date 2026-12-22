"""Orçamento I: cobrança na entrada (T7-17, spec 07 R13, R18 e `remaining` de R14). Usa o banco."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import FrozenClock
from app.core.errors import BudgetExceededError, TariffNotFoundError
from app.core.tariffs import Tariffs, load_tariffs
from app.core.usage import current_charge
from app.domain.enums import ImportKind, JobStatus
from app.domain.models import JobOptions
from app.repositories import imports as imports_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import JobRow, ProviderUsageRow
from app.repositories.types import JobCreate
from app.worker.budget import PostgresBudgetGate

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "t7"
Run = Callable[[Awaitable[Any]], Any]
MakeJob = Callable[..., uuid.UUID]
UM_CENTAVO = Decimal("0.0050")


@pytest.fixture
def t7_tariffs() -> Tariffs:
    return load_tariffs(FIX / "tariffs.toml")


@pytest.fixture
def gate(
    session_factory: async_sessionmaker[AsyncSession], t7_tariffs: Tariffs, clock: FrozenClock
) -> PostgresBudgetGate:
    return PostgresBudgetGate(session_factory=session_factory, tariffs=t7_tariffs, clock=clock)


@pytest.fixture
def make_job(db_session: AsyncSession, run: Run, clock: FrozenClock) -> MakeJob:
    def _make(
        budget: str = "1.00",
        status: JobStatus = JobStatus.RUNNING,
        spent: str = "0",
        reserved: str = "0",
    ) -> uuid.UUID:
        async def _go() -> uuid.UUID:
            import_id, _ = await imports_repo.create_import(
                db_session,
                kind=ImportKind.COMPANIES,
                filename="b.csv",
                sha256=uuid.uuid4().hex * 2,
                now=clock.now(),
            )
            job_id, _ = await jobs_repo.create_job(
                db_session,
                JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal(budget)),
                now=clock.now(),
            )
            if status is not JobStatus.QUEUED:
                await jobs_repo.set_job_status(db_session, job_id, status, now=clock.now())
            row = await jobs_repo.get_job(db_session, job_id)
            assert row is not None
            row.spent_usd = Decimal(spent)
            row.reserved_usd = Decimal(reserved)
            await db_session.flush()
            return job_id

        result: uuid.UUID = run(_go())
        return result

    return _make


async def _job(session: AsyncSession, job_id: uuid.UUID) -> JobRow:
    session.expire_all()
    row = await jobs_repo.get_job(session, job_id)
    assert row is not None
    return row


async def _usage(session: AsyncSession, job_id: uuid.UUID | None) -> list[ProviderUsageRow]:
    session.expire_all()
    cond = (
        ProviderUsageRow.job_id.is_(None) if job_id is None else ProviderUsageRow.job_id == job_id
    )
    return list((await session.execute(select(ProviderUsageRow).where(cond))).scalars())


def test_reserva_na_entrada_e_uso_com_custo_real_nulo(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search") as c:
            assert current_charge.get() is c
            assert (c.units, c.estimated_cost_usd) == (1, UM_CENTAVO)
            assert (await _job(db_session, job_id)).reserved_usd == UM_CENTAVO
            usos = await _usage(db_session, job_id)
            assert len(usos) == 1
            assert usos[0].actual_cost_usd is None
            assert usos[0].units == 1
            assert usos[0].estimated_cost_usd == UM_CENTAVO
        assert current_charge.get() is None

    run(_go())


def test_tres_unidades_reservam_o_triplo(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(
            job_id=job_id, provider="fake-search", operation="search", units=3
        ) as c:
            assert c.estimated_cost_usd == Decimal("0.0150")
            assert (await _job(db_session, job_id)).reserved_usd == Decimal("0.0150")
            assert (await _usage(db_session, job_id))[0].units == 3

    run(_go())


def test_arredondamento_decimal_exato(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    assert Decimal("0.0039") * 3 == Decimal("0.0117")
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(
            job_id=job_id, provider="fake-verifier", operation="verify", units=3
        ) as c:
            assert c.estimated_cost_usd == Decimal("0.0117")
            assert (await _job(db_session, job_id)).reserved_usd == Decimal("0.0117")

    run(_go())


def test_saldo_insuficiente_recusa_sem_alterar_nada(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job(budget="0.0049")

    async def _go() -> None:
        with pytest.raises(BudgetExceededError):
            async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
                raise AssertionError("não deveria entrar")
        assert (await _job(db_session, job_id)).reserved_usd == 0
        assert await _usage(db_session, job_id) == []
        assert current_charge.get() is None

    run(_go())


def test_saldo_exatamente_igual_concede(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job(budget="0.0050")

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
            assert (await _job(db_session, job_id)).reserved_usd == UM_CENTAVO

    run(_go())


@pytest.mark.parametrize(
    "status",
    [JobStatus.QUEUED, JobStatus.PAUSED_BUDGET, JobStatus.CANCELLED, JobStatus.COMPLETED],
)
def test_job_fora_de_running_recusa(
    gate: PostgresBudgetGate,
    make_job: MakeJob,
    db_session: AsyncSession,
    run: Run,
    status: JobStatus,
) -> None:
    job_id = make_job(status=status)

    async def _go() -> None:
        with pytest.raises(BudgetExceededError):
            async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
                raise AssertionError("não deveria entrar")
        assert (await _job(db_session, job_id)).reserved_usd == 0
        assert await _usage(db_session, job_id) == []

    run(_go())


def test_sem_tarifa_levanta_e_nao_grava(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        with pytest.raises(TariffNotFoundError):
            async with gate.charge(job_id=job_id, provider="sem-tarifa", operation="search"):
                raise AssertionError("não deveria entrar")
        assert (await _job(db_session, job_id)).reserved_usd == 0
        assert await _usage(db_session, job_id) == []

    run(_go())


@pytest.mark.parametrize(
    ("status", "budget"),
    [
        (JobStatus.RUNNING, "0"),
        (JobStatus.PAUSED_BUDGET, "1.00"),
        (JobStatus.CANCELLED, "1.00"),
    ],
)
def test_custo_zero_sempre_concede(
    gate: PostgresBudgetGate,
    make_job: MakeJob,
    db_session: AsyncSession,
    run: Run,
    status: JobStatus,
    budget: str,
) -> None:
    job_id = make_job(budget=budget, status=status)

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake", operation="search") as c:
            assert c.estimated_cost_usd == 0
            assert (await _job(db_session, job_id)).reserved_usd == 0
            assert len(await _usage(db_session, job_id)) == 1

    run(_go())


def test_units_zero_levanta_value_error(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        with pytest.raises(ValueError, match="units"):
            async with gate.charge(
                job_id=job_id, provider="fake-search", operation="search", units=0
            ):
                raise AssertionError("não deveria entrar")
        assert await _usage(db_session, job_id) == []

    run(_go())


def test_sem_job_so_grava_o_uso(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=None, provider="fake-search", operation="search"):
            assert (await _job(db_session, job_id)).reserved_usd == 0
            usos = await _usage(db_session, None)
            assert len(usos) == 1
            assert usos[0].job_id is None
            assert usos[0].actual_cost_usd is None

    run(_go())


def test_remaining_desconta_gasto_e_reservado(
    gate: PostgresBudgetGate, make_job: MakeJob, run: Run
) -> None:
    job_id = make_job(budget="1.00", spent="0.30", reserved="0.20")
    assert run(gate.remaining(job_id)) == Decimal("0.50")


def test_remaining_de_job_inexistente_e_zero(gate: PostgresBudgetGate, run: Run) -> None:
    assert run(gate.remaining(uuid.uuid4())) == Decimal("0")


def test_remaining_nunca_e_negativo(gate: PostgresBudgetGate, make_job: MakeJob, run: Run) -> None:
    job_id = make_job(budget="0.10", spent="0.10", reserved="0.05")
    assert run(gate.remaining(job_id)) == Decimal("0")
