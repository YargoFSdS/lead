"""Montagem do roteador, saúde e rota coringa (plano T8-30; spec 08 §5.1, R3)."""

from __future__ import annotations

import logging
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute

import app.api.router as router_module
from app.api.router import build_router, build_router_with
from app.api.services import ApiServices
from tests.unit.t8._dubles import make_deps

ROTAS = {
    ("GET", "/health"),
    ("POST", "/imports"),
    ("POST", "/jobs"),
    ("GET", "/jobs/{job_id}"),
    ("POST", "/jobs/{job_id}/cancel"),
    ("POST", "/exports"),
    ("POST", "/privacy/suppressions"),
}


def _conjunto(router: Any) -> set[tuple[str, str]]:
    return {
        (metodo, rota.path)
        for rota in router.routes
        if isinstance(rota, APIRoute) and rota.name != "fallback"
        for metodo in rota.methods
    }


def _client(session_factory: Any = None) -> httpx.AsyncClient:
    deps = make_deps(session_factory=session_factory)
    app = FastAPI()
    app.include_router(build_router_with(deps, ApiServices()), prefix="/api/v1")
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def test_build_router_with_tem_as_sete_rotas_e_a_coringa() -> None:
    router = build_router_with(make_deps(), ApiServices())

    assert _conjunto(router) == ROTAS
    coringa = [r for r in router.routes if getattr(r, "name", None) == "fallback"]
    assert len(coringa) == 1
    assert coringa[0].include_in_schema is False  # type: ignore[attr-defined]
    assert router.routes[-1] is coringa[0]


def test_build_router_devolve_o_mesmo_conjunto() -> None:
    assert _conjunto(build_router(make_deps())) == ROTAS


def test_openapi_gera_sem_a_coringa() -> None:
    app = FastAPI()
    app.include_router(build_router(make_deps()), prefix="/api/v1")

    paths = app.openapi()["paths"]

    assert set(paths) == {f"/api/v1{p}" for _, p in ROTAS}


async def test_rota_inexistente_e_404_sem_chave() -> None:
    async with _client() as client:
        resposta = await client.get("/api/v1/rota-inexistente")

    assert resposta.status_code == 404
    assert resposta.json()["code"] == "API_NOT_FOUND"
    assert resposta.headers["content-type"].startswith("application/problem+json")


@pytest.mark.parametrize(
    ("metodo", "caminho"), [("DELETE", "/api/v1/jobs"), ("GET", "/api/v1/imports")]
)
async def test_metodo_errado_em_rota_de_negocio_e_405(metodo: str, caminho: str) -> None:
    async with _client() as client:
        resposta = await client.request(metodo, caminho)

    assert resposta.status_code == 405
    assert resposta.json()["code"] == "API_METHOD_NOT_ALLOWED"


class _FactoryQuebrada:
    def __call__(self) -> Any:
        raise ConnectionError("senha=segredo")


async def test_health_com_banco_inacessivel_e_503_e_loga_so_o_tipo(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    async with _client(_FactoryQuebrada()) as client:
        resposta = await client.get("/api/v1/health")

    assert resposta.status_code == 503
    assert resposta.json() == {"status": "degraded", "database": "error"}
    registros = [r for r in caplog.records if r.getMessage() == "health.db_error"]
    assert len(registros) == 1
    assert "segredo" not in resposta.text


async def test_health_timeout_trocado_no_modulo_vale_para_a_rota(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    class _Lenta:
        async def __aenter__(self) -> _Lenta:
            await asyncio.sleep(5)
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

    monkeypatch.setattr(router_module, "HEALTH_TIMEOUT_SECONDS", 0.01)
    async with _client(lambda: _Lenta()) as client:
        resposta = await client.get("/api/v1/health")

    assert resposta.status_code == 503
    assert resposta.json() == {"status": "degraded", "database": "error"}


@pytest.mark.parametrize("metodo", ["TRACE", "CONNECT"])
async def test_trace_e_connect_respondem_problem_json(metodo: str) -> None:
    async with _client() as client:
        r = await client.request(metodo, "/api/v1/jobs")
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-request-id"]
