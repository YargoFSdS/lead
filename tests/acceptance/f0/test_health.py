"""GET /api/v1/health e documentação OpenAPI (spec 00, §5.9, §5.10)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import httpx
import pytest

from app.core.settings import Settings
from app.domain.deps import Deps
from app.main import create_app


def _get(run: Callable[..., Any], deps: Deps, path: str) -> httpx.Response:
    app = create_app(deps)

    async def chamar() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(path)

    response: httpx.Response = run(chamar())
    return response


def test_health_ok(run: Callable[..., Any], deps: Deps) -> None:
    response = _get(run, deps, "/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_health_sem_banco_devolve_503(run: Callable[..., Any], deps: Deps) -> None:
    class Quebrada:
        def __call__(self) -> Any:
            raise ConnectionError("banco fora")

    broken = replace(deps, session_factory=Quebrada())  # type: ignore[arg-type]
    response = _get(run, broken, "/api/v1/health")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "error"}


def test_docs_em_desenvolvimento(run: Callable[..., Any], deps: Deps) -> None:
    dev = replace(deps, settings=deps.settings.model_copy(update={"app_env": "development"}))
    assert _get(run, dev, "/docs").status_code == 200
    assert _get(run, dev, "/openapi.json").status_code == 200


def test_docs_some_em_producao(run: Callable[..., Any], deps: Deps) -> None:
    prod_settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="production",
        database_url=deps.settings.database_url,
        api_key="chave-de-api-de-producao-com-tamanho",
        suppression_pepper="p" * 40,
        crawler_user_agent="LeadIntelligenceBR/0.1 (+https://exemplo.test/bot)",
    )
    prod = replace(deps, settings=prod_settings)
    assert _get(run, prod, "/docs").status_code == 404
    assert _get(run, prod, "/openapi.json").status_code == 404


def test_create_app_guarda_deps(deps: Deps) -> None:
    assert create_app(deps).state.deps is deps


@pytest.mark.parametrize("path", ["/health", "/api/health"])
def test_health_so_sob_prefixo(run: Callable[..., Any], deps: Deps, path: str) -> None:
    assert _get(run, deps, path).status_code == 404


def test_health_sem_banco_registra_so_o_tipo_da_excecao(
    run: Callable[..., Any], deps: Deps, capsys: pytest.CaptureFixture[str]
) -> None:
    class Quebrada:
        def __call__(self) -> Any:
            raise ConnectionError("banco fora joao@exemplo.com.br")

    broken = replace(deps, session_factory=Quebrada())  # type: ignore[arg-type]
    assert _get(run, broken, "/api/v1/health").status_code == 503
    out = capsys.readouterr().out
    assert '"event": "health.db_error"' in out
    assert '"exc_type": "ConnectionError"' in out
    assert "joao" not in out


def test_health_com_banco_lento_devolve_503_no_prazo(
    run: Callable[..., Any], deps: Deps, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api import router

    class Lenta:
        async def __aenter__(self) -> Lenta:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def execute(self, *args: object) -> None:
            await asyncio.sleep(30)

    monkeypatch.setattr(router, "HEALTH_TIMEOUT_SECONDS", 0.05)
    slow = replace(deps, session_factory=lambda: Lenta())  # type: ignore[arg-type,return-value]
    response = _get(run, slow, "/api/v1/health")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "error"}
