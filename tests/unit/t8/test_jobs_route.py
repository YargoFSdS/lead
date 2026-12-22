"""POST /jobs: montagem das respostas e estimativa com dublês (plano T8-33; spec 08 R5 a R7)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from app.api.router import build_router_with
from app.api.routes import jobs as jobs_route
from app.api.routes.jobs import accepted_response, estimate_response
from app.api.services import ApiServices
from app.core.errors import TariffNotFoundError
from app.core.settings import Settings
from app.domain.enums import JobStatus, Step
from app.domain.models import JobEstimate, JobOptions
from tests.unit.t8._dubles import FakeSessionFactory, make_deps

CHAVE = "chave-de-teste-0123456789abcdef0123"
IMPORT_ID = UUID("11111111-2222-4333-8444-555555555555")
JOB_ID = UUID("99999999-2222-4333-8444-555555555555")
NOW = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def test_accepted_response_formata_orcamento_e_le_opcoes() -> None:
    linha = SimpleNamespace(
        id=JOB_ID,
        status=JobStatus.QUEUED,
        import_id=IMPORT_ID,
        max_companies=5,
        budget_usd=Decimal("20.000000"),
        options={"search_enabled": True, "llm_enabled": False, "email_verification_enabled": True},
        created_at=NOW,
    )

    corpo = accepted_response(linha).model_dump(mode="json")

    assert corpo == {
        "job_id": str(JOB_ID),
        "status": "QUEUED",
        "import_id": str(IMPORT_ID),
        "max_companies": 5,
        "budget_usd": "20.00",
        "options": {
            "search_enabled": True,
            "llm_enabled": False,
            "email_verification_enabled": True,
        },
        "created_at": "2026-12-22T12:00:00Z",
    }


def test_estimate_response_quatro_parcelas_com_duas_casas() -> None:
    estimativa = JobEstimate(
        companies=3,
        by_step={Step.DOMAIN_FREE: 2, Step.CONTACTS: 1},
        estimated_cost_usd={
            "search": Decimal("0.5"),
            "llm": Decimal("0.010000"),
            "email_verification": Decimal("0.03"),
            "total": Decimal("0.54"),
        },
        assumptions=("a", "b"),
    )

    corpo = estimate_response(estimativa).model_dump(mode="json")

    assert corpo["companies"] == 3
    assert corpo["by_step"] == {"DOMAIN_FREE": 2, "CONTACTS": 1}
    assert corpo["estimated_cost_usd"] == {
        "search": "0.50",
        "llm": "0.01",
        "email_verification": "0.03",
        "total": "0.54",
    }
    assert corpo["assumptions"] == ["a", "b"]
    assert isinstance(estimate_response(estimativa).assumptions, list)


class Estimador:
    def __init__(self, erro: Exception | None = None) -> None:
        self.erro = erro
        self.calls: list[tuple[UUID, int | None, JobOptions]] = []

    async def __call__(
        self, deps: Any, *, import_id: UUID, max_companies: int | None, options: JobOptions
    ) -> JobEstimate:
        self.calls.append((import_id, max_companies, options))
        if self.erro is not None:
            raise self.erro
        return JobEstimate(
            companies=1,
            by_step={Step.REGISTRY: 1},
            estimated_cost_usd={
                "search": Decimal("0"),
                "llm": Decimal("0"),
                "email_verification": Decimal("0"),
                "total": Decimal("0"),
            },
            assumptions=(),
        )


def _client(estimador: Estimador, monkeypatch: pytest.MonkeyPatch) -> httpx.AsyncClient:
    async def get_import(session: Any, import_id: UUID) -> Any:
        return SimpleNamespace(kind="COMPANIES", status="COMPLETED")

    monkeypatch.setattr(jobs_route.imports_repo, "get_import", get_import)
    settings = Settings(_env_file=None, api_key=CHAVE)  # type: ignore[arg-type]
    deps = make_deps(settings=settings, session_factory=FakeSessionFactory())
    app = FastAPI()
    services = ApiServices(estimate_job=estimador)
    app.include_router(build_router_with(deps, services), prefix="/api/v1")
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_estimate_only_sem_chave_chama_o_estimador(monkeypatch: pytest.MonkeyPatch) -> None:
    estimador = Estimador()
    async with _client(estimador, monkeypatch) as client:
        resposta = await client.post(
            "/api/v1/jobs",
            headers={"X-API-Key": CHAVE},
            json={
                "import_id": str(IMPORT_ID),
                "max_companies": 7,
                "estimate_only": True,
                "options": {"search_enabled": True},
            },
        )

    assert resposta.status_code == 200
    assert estimador.calls == [(IMPORT_ID, 7, JobOptions(search_enabled=True))]
    assert resposta.json()["estimated_cost_usd"]["total"] == "0.00"


async def test_tarifa_ausente_vira_503(monkeypatch: pytest.MonkeyPatch) -> None:
    estimador = Estimador(TariffNotFoundError("segredo-interno"))
    async with _client(estimador, monkeypatch) as client:
        resposta = await client.post(
            "/api/v1/jobs",
            headers={"X-API-Key": CHAVE},
            json={"import_id": str(IMPORT_ID), "estimate_only": True},
        )

    assert resposta.status_code == 503
    assert resposta.json()["code"] == "API_ESTIMATE_UNAVAILABLE"
    assert "segredo-interno" not in resposta.text


def test_estimate_response_aceita_parcela_acima_de_um_milhao() -> None:
    estimativa = JobEstimate(
        companies=10_000_000,
        by_step={Step.DOMAIN_FREE: 10_000_000},
        estimated_cost_usd={
            "search": Decimal("1000000.00"),
            "llm": Decimal("2500000.126"),
            "email_verification": Decimal("0"),
            "total": Decimal("3500000.126"),
        },
        assumptions=(),
    )

    corpo = estimate_response(estimativa).model_dump(mode="json")

    assert corpo["estimated_cost_usd"]["search"] == "1000000.00"
    assert corpo["estimated_cost_usd"]["llm"] == "2500000.13"
    assert corpo["estimated_cost_usd"]["total"] == "3500000.13"
