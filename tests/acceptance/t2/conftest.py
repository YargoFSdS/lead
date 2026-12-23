"""Estado, fixtures, helpers e steps comuns da T2 (spec 02 Parte I, §I.7; plano T2-01).

Os steps de carga e de etapa de cada `.feature` ficam nos `test_*.py` da trilha. Aqui: o estado
`T2State`, a fixture `handlers` (com o `RegistryStepHandler` no lugar do stub) e os três steps
usados pelos dois `.feature`. Steps são síncronos; código assíncrono passa pela fixture `run`.
"""

from __future__ import annotations

import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pytest_bdd import parsers, then
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.domain.deps import Deps
from app.domain.enums import Eligibility, JobStatus, Step
from app.domain.models import JobOptions, RegistryLoadSummary, StepContext
from app.domain.ports import StepHandler
from app.repositories import companies as companies_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories.models import CompanyDomainRow, ContactRow, JobItemRow
from app.services.registry.handler import RegistryStepHandler
from app.wiring import build_handlers
from tests.acceptance.conftest import ScenarioState, create_scenario_job
from tests.conftest import TEST_NOW


@dataclass
class T2State:
    """Estado mutável de um cenário da T2 (convenções dos steps, plano T2-01)."""

    root: Path
    folders: dict[str, Path] = field(default_factory=dict)
    cells: list[str] = field(default_factory=list)
    is_free_domain: Callable[[str], bool] | None = None
    summaries: list[RegistryLoadSummary] = field(default_factory=list)
    error: Exception | None = None
    batches: list[list[dict[str, str | None]]] = field(default_factory=list)
    opened: list[str] = field(default_factory=list)
    load_time: datetime | None = None
    current_cnpj: str | None = None
    item: Any = None
    network_attempts: int = 0
    cli_code: int | None = None
    cli_out: str = ""
    cli_err: str = ""


@pytest.fixture
def t2(tmp_path: Path, log_lines: list[str]) -> T2State:
    """`log_lines` vem antes do Quando: o log da carga precisa estar ligado desde o início."""
    return T2State(root=tmp_path / "listas")


@pytest.fixture
def handlers(deps: Deps) -> dict[Step, StepHandler]:
    """Handlers da Fase 0, com o `RegistryStepHandler` real no lugar do stub de REGISTRY."""
    montados = build_handlers(deps)
    montados[Step.REGISTRY] = RegistryStepHandler(deps)
    return montados


def hora(texto: str) -> datetime:
    """`hora("09:00")` é `TEST_NOW` com a mesma data e a hora dada (o relógio não muda)."""
    horas, minutos = (int(parte) for parte in texto.split(":"))
    return TEST_NOW.replace(hour=horas, minute=minutos)


def _conta_conexoes(original: Callable[..., Any], t2: T2State) -> Callable[..., Any]:
    def espiao(*args: Any, **kwargs: Any) -> Any:
        t2.network_attempts += 1
        return original(*args, **kwargs)

    return espiao


def _reserva_item(
    ctx: ScenarioState,
    nome: str,
    step: Step,
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> Any:
    """Cria o job se preciso, põe RUNNING, enfileira e reserva o item (como `_when_38`)."""
    if ctx.job_id is None:
        create_scenario_job(ctx, db_session, run, clock.now(), options=JobOptions())
    run(
        jobs_repo.set_job_status(
            db_session,
            ctx.job_id,
            JobStatus.RUNNING,
            now=clock.now(),
            expected={JobStatus.QUEUED},
        )
    )
    company_id = ctx.companies[nome]
    run(items_repo.enqueue_items(db_session, ctx.job_id, [company_id], step, now=clock.now()))
    claimed = run(items_repo.claim_items(db_session, now=clock.now(), limit=1, job_id=ctx.job_id))
    assert [(c.company_id, c.step) for c in claimed] == [(company_id, step)]
    return claimed[0]


def roda_registry(
    t2: T2State,
    ctx: ScenarioState,
    nome: str,
    handlers: dict[Step, Any],
    db_session: AsyncSession,
    run: Callable[..., Any],
    clock: Any,
) -> None:
    """Roda a etapa REGISTRY para a empresa `nome` (chave de `ctx.companies`).

    Na primeira vez reserva o item; nas seguintes reaproveita `t2.item`, que já está reservado.
    Conta tentativas de conexão de rede (devem ser zero). `NotImplementedError` propaga.
    """
    if t2.item is None:
        t2.item = _reserva_item(ctx, nome, Step.REGISTRY, db_session, run, clock)
    item = t2.item
    contexto = StepContext(
        job_id=item.job_id,
        job_item_id=item.id,
        company_id=item.company_id,
        step=item.step,
        options=item.options,
        attempt=1,
    )
    ctx.result = None
    ctx.error = None
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket.socket, "connect", _conta_conexoes(socket.socket.connect, t2))
        mp.setattr(socket, "create_connection", _conta_conexoes(socket.create_connection, t2))
        try:
            ctx.result = run(handlers[Step.REGISTRY].handle(contexto))
        except AppError as erro:
            ctx.error = erro


def empresa_da_etapa(
    t2: T2State, ctx: ScenarioState, db_session: AsyncSession, run: Callable[..., Any]
) -> UUID:
    """Id da empresa "da etapa": a de `t2.current_cnpj`, ou a do único item do job do cenário."""
    if t2.current_cnpj is not None:
        return ctx.companies[t2.current_cnpj]
    ids = run(
        db_session.scalars(select(JobItemRow.company_id).where(JobItemRow.job_id == ctx.job_id))
    )
    empresas = list(ids.all())
    assert len(empresas) == 1, f"esperava 1 item no job, achei {len(empresas)}"
    return empresas[0]


@then(parsers.parse("a elegibilidade da empresa fica {elegibilidade}"))
def _then_elegibilidade(
    elegibilidade: str,
    t2: T2State,
    ctx: ScenarioState,
    db_session: AsyncSession,
    run: Callable[..., Any],
) -> None:
    db_session.expire_all()
    company = run(
        companies_repo.get_company(db_session, empresa_da_etapa(t2, ctx, db_session, run))
    )
    assert company is not None
    assert company.eligibility == Eligibility[elegibilidade]


@then("nenhum contato foi criado")
def _then_nenhum_contato(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    total = run(db_session.scalar(select(func.count()).select_from(ContactRow)))
    assert total == 0


@then("nenhum vínculo de domínio foi criado")
def _then_nenhum_vinculo(db_session: AsyncSession, run: Callable[..., Any]) -> None:
    total = run(db_session.scalar(select(func.count()).select_from(CompanyDomainRow)))
    assert total == 0
