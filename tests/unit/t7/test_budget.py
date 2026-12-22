"""Orçamento I: cobrança na entrada (T7-17, spec 07 R13, R18 e `remaining` de R14). Usa o banco."""

from __future__ import annotations

import asyncio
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
from app.core.usage import current_charge, report_usage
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


# ---------------------------------------------------------------- T7-18: liquidação (R14)


async def _estado(
    session: AsyncSession, job_id: uuid.UUID
) -> tuple[Decimal, Decimal, list[ProviderUsageRow]]:
    job = await _job(session, job_id)
    return job.reserved_usd, job.spent_usd, await _usage(session, job_id)


def test_saida_normal_sem_report_liquida_pelo_estimado(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
            pass
        reservado, gasto, usos = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, UM_CENTAVO)
        assert (usos[0].units, usos[0].actual_cost_usd) == (1, UM_CENTAVO)

    run(_go())


def test_report_units_zero_liquida_zero(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
            report_usage(units=0)
        reservado, gasto, usos = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, 0)
        assert (usos[0].units, usos[0].actual_cost_usd) == (0, 0)

    run(_go())


def test_report_units_menor_que_reservado_cobra_so_o_real(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search", units=3):
            report_usage(units=2)
        reservado, gasto, usos = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, Decimal("0.0100"))
        assert (usos[0].units, usos[0].actual_cost_usd) == (2, Decimal("0.0100"))

    run(_go())


def test_report_actual_cost(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
            report_usage(actual_cost_usd=Decimal("0.0007"))
        reservado, gasto, usos = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, Decimal("0.0007"))
        assert usos[0].units == 1

    run(_go())


def test_excecao_sem_report_libera_e_relanca(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        erro = KeyError("x")
        with pytest.raises(KeyError) as info:
            async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
                raise erro
        assert info.value is erro
        reservado, gasto, usos = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, 0)
        assert (usos[0].units, usos[0].actual_cost_usd) == (0, 0)

    run(_go())


def test_excecao_depois_de_report_liquida_o_reportado(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async def _corpo() -> None:
            async with gate.charge(
                job_id=job_id, provider="fake-search", operation="search", units=3
            ):
                report_usage(units=1)
                raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            await _corpo()
        reservado, gasto, usos = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, UM_CENTAVO)
        assert (usos[0].units, usos[0].actual_cost_usd) == (1, UM_CENTAVO)

    run(_go())


def test_cancelled_error_libera_mesmo_com_segundo_cancel(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        entrou = asyncio.Event()

        async def _corpo() -> None:
            async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
                entrou.set()
                await asyncio.sleep(30)

        tarefa = asyncio.create_task(_corpo())
        await entrou.wait()
        tarefa.cancel()
        await asyncio.sleep(0)
        tarefa.cancel()  # segundo cancel durante a saída
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        reservado, gasto, usos = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, 0)
        assert (usos[0].units, usos[0].actual_cost_usd) == (0, 0)
        assert current_charge.get() is None

    run(_go())


def test_apos_o_bloco_charge_esta_liquidada(
    gate: PostgresBudgetGate, make_job: MakeJob, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search") as c:
            assert c.settled is False
        assert c.settled is True
        with pytest.raises(RuntimeError):
            c.report(units=1)

    run(_go())


def test_metadata_decimal_vira_str(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
            report_usage(metadata={"credits": Decimal("1.5"), "model": "m", "input_tokens": 3})
        meta = (await _usage(db_session, job_id))[0].metadata_minimized
        assert meta == {"credits": "1.5", "model": "m", "input_tokens": 3}

    run(_go())


def test_dois_reports_somam_unidades(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=job_id, provider="fake-search", operation="search", units=3):
            report_usage(units=1)
            report_usage(units=1)
        usos = await _usage(db_session, job_id)
        assert (usos[0].units, usos[0].actual_cost_usd) == (2, Decimal("0.0100"))

    run(_go())


def test_current_charge_restaurado_e_tarefas_isoladas(
    gate: PostgresBudgetGate, make_job: MakeJob, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        vistos: list[object] = []

        async def _t(units: int) -> None:
            async with gate.charge(
                job_id=job_id, provider="fake-search", operation="search", units=units
            ) as c:
                await asyncio.sleep(0)
                vistos.append((current_charge.get() is c, c.units))

        # sequenciais: a sessão de teste compartilha uma conexão (sem concorrência real)
        await asyncio.create_task(_t(1))
        await asyncio.create_task(_t(2))
        assert sorted(vistos) == [(True, 1), (True, 2)]  # type: ignore[type-var]
        assert current_charge.get() is None

    run(_go())


def test_sem_job_liquida_so_o_uso(
    gate: PostgresBudgetGate, make_job: MakeJob, db_session: AsyncSession, run: Run
) -> None:
    job_id = make_job()

    async def _go() -> None:
        async with gate.charge(job_id=None, provider="fake-search", operation="search"):
            pass
        usos = await _usage(db_session, None)
        assert (usos[0].units, usos[0].actual_cost_usd) == (1, UM_CENTAVO)
        reservado, gasto, _ = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, 0)

    run(_go())


def test_cancelamento_na_entrada_nao_deixa_reserva_nem_entra_no_bloco(
    gate: PostgresBudgetGate,
    make_job: MakeJob,
    db_session: AsyncSession,
    run: Run,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R14: cancelar a entrada do `charge` não deixa reserva aberta (shield na entrada)."""
    from app.repositories import provider_usage as usage_repo

    job_id = make_job()
    original = usage_repo.record_usage

    async def _lento(*args: Any, **kwargs: Any) -> Any:
        dentro.set()
        await liberar.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(usage_repo, "record_usage", _lento)

    async def _go() -> None:
        entrou_no_bloco: list[bool] = []

        async def _corpo() -> None:
            async with gate.charge(job_id=job_id, provider="fake-search", operation="search"):
                entrou_no_bloco.append(True)

        tarefa = asyncio.create_task(_corpo())
        await dentro.wait()
        tarefa.cancel()
        await asyncio.sleep(0)
        tarefa.cancel()
        liberar.set()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
        assert entrou_no_bloco == []
        reservado, gasto, usos = await _estado(db_session, job_id)
        assert (reservado, gasto) == (0, 0)
        assert [(u.units, u.actual_cost_usd) for u in usos] == [(0, 0)]
        assert current_charge.get() is None

    dentro = asyncio.Event()
    liberar = asyncio.Event()
    run(_go())
