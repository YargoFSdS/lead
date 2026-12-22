"""Progresso e cancelamento de jobs (plano T8-34; spec 08 R8 e R9), com dublês sem banco."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from app.api import queries
from app.api.router import build_router_with
from app.api.services import ApiServices
from app.core.settings import Settings
from app.domain.constants import STEP_ORDER
from app.domain.enums import JobItemStatus, JobStatus, Step
from app.repositories import jobs as jobs_repo
from tests.unit.t8._dubles import FakeSessionFactory, make_deps

CHAVE = "chave-de-teste-0123456789abcdef0123"
JOB_ID = UUID("99999999-2222-4333-8444-555555555555")
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


# ---------- progresso (fill_progress) ----------


def test_fill_progress_vazio_tem_as_seis_etapas_com_os_sete_status_em_zero() -> None:
    progresso = queries.fill_progress({})

    assert set(progresso) == set(Step)
    assert len(progresso) == 6
    for etapa in Step:
        assert set(progresso[etapa]) == set(JobItemStatus)
        assert all(valor == 0 for valor in progresso[etapa].values())


def test_fill_progress_preenche_os_pares_dados_e_zera_o_resto() -> None:
    contagens = {
        (Step.DOMAIN_FREE, JobItemStatus.DONE): 3,
        (Step.DOMAIN_FREE, JobItemStatus.RUNNING): 1,
    }

    progresso = queries.fill_progress(contagens)

    assert progresso[Step.DOMAIN_FREE][JobItemStatus.DONE] == 3
    assert progresso[Step.DOMAIN_FREE][JobItemStatus.RUNNING] == 1
    assert progresso[Step.DOMAIN_FREE][JobItemStatus.PENDING] == 0
    for etapa in Step:
        if etapa is Step.DOMAIN_FREE:
            continue
        assert all(valor == 0 for valor in progresso[etapa].values())


def test_fill_progress_segue_a_ordem_de_step_order() -> None:
    progresso = queries.fill_progress({})

    assert list(progresso) == list(STEP_ORDER)


# ---------- cancelamento (POST /jobs/{job_id}/cancel) ----------


class CancelDouble:
    def __init__(self, resultado: bool) -> None:
        self.resultado = resultado
        self.calls: list[UUID] = []

    async def __call__(self, deps: Any, job_id: UUID) -> bool:
        self.calls.append(job_id)
        return self.resultado


def _client(
    cancelador: CancelDouble, monkeypatch: pytest.MonkeyPatch, status_no_banco: JobStatus | None
) -> httpx.AsyncClient:
    async def get_job(session: Any, job_id: UUID) -> Any:
        if status_no_banco is None:
            return None
        return SimpleNamespace(id=job_id, status=status_no_banco)

    monkeypatch.setattr(jobs_repo, "get_job", get_job)
    settings = Settings(_env_file=None, api_key=CHAVE)  # type: ignore[arg-type]
    deps = make_deps(settings=settings, session_factory=FakeSessionFactory())
    app = FastAPI()
    services = ApiServices(cancel_job=cancelador)
    app.include_router(build_router_with(deps, services), prefix="/api/v1")
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def _cancela(
    cancelador: CancelDouble, monkeypatch: pytest.MonkeyPatch, status_no_banco: JobStatus | None
) -> httpx.Response:
    async with _client(cancelador, monkeypatch, status_no_banco) as client:
        return await client.post(f"/api/v1/jobs/{JOB_ID}/cancel", headers={"X-API-Key": CHAVE})


async def test_cancelamento_aceito_devolve_200_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    cancelador = CancelDouble(True)

    resposta = await _cancela(cancelador, monkeypatch, None)

    assert resposta.status_code == 200
    assert resposta.json() == {"job_id": str(JOB_ID), "status": "CANCELLED"}
    assert cancelador.calls == [JOB_ID]


async def test_recusado_e_inexistente_devolve_404(monkeypatch: pytest.MonkeyPatch) -> None:
    resposta = await _cancela(CancelDouble(False), monkeypatch, None)

    assert resposta.status_code == 404
    assert resposta.json()["code"] == "API_JOB_NOT_FOUND"


async def test_recusado_mas_ja_cancelado_devolve_200(monkeypatch: pytest.MonkeyPatch) -> None:
    resposta = await _cancela(CancelDouble(False), monkeypatch, JobStatus.CANCELLED)

    assert resposta.status_code == 200
    assert resposta.json() == {"job_id": str(JOB_ID), "status": "CANCELLED"}


@pytest.mark.parametrize(
    "estado",
    [JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_ERRORS, JobStatus.FAILED],
)
async def test_recusado_com_job_encerrado_devolve_409(
    monkeypatch: pytest.MonkeyPatch, estado: JobStatus
) -> None:
    resposta = await _cancela(CancelDouble(False), monkeypatch, estado)

    assert resposta.status_code == 409
    assert resposta.json()["code"] == "API_JOB_NOT_CANCELLABLE"
