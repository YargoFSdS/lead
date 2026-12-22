"""Rota POST /exports com `iter_contact_rows` trocado por dublê (spec 08, R12 a R14, R19)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import APIRouter, FastAPI

from app.api.route_class import make_problem_route
from app.api.routes import exports
from app.api.services import ApiServices
from app.core.settings import Settings
from app.domain.enums import ContactOrigin, ContactType, Department
from app.services.export.columns import CONTACT_EXPORT_COLUMNS
from app.services.export.contacts import ContactExportFilters, ExportStats
from tests.unit.t8._dubles import make_deps

ROW = tuple(f"v{i}" for i in range(len(CONTACT_EXPORT_COLUMNS)))


def _app() -> FastAPI:
    router = APIRouter()
    exports.register(router, make_deps(), ApiServices())
    app = FastAPI()
    app.include_router(router)
    return app


def _post_com_rota(body: dict[str, Any]) -> httpx.Response:
    chave = "chave-de-teste-0123456789abcdef0123"
    settings = Settings(_env_file=None, api_key=chave)  # type: ignore[arg-type]
    deps = make_deps(settings=settings)
    router = APIRouter(route_class=make_problem_route(deps))
    exports.register(router, deps, ApiServices())
    app = FastAPI()
    app.include_router(router)

    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            return await client.post("/exports", json=body, headers={"X-API-Key": chave})

    return asyncio.run(go())


def _post(body: dict[str, Any]) -> httpx.Response:
    async def go() -> httpx.Response:
        transport = httpx.ASGITransport(app=_app())
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            return await client.post("/exports", json=body)

    return asyncio.run(go())


def _fake(monkeypatch: pytest.MonkeyPatch, rows: list[tuple[str, ...]], seen: list[Any]) -> None:
    def fake(*args: Any, **kwargs: Any) -> AsyncIterator[tuple[str, ...]]:
        seen.append(args)
        stats: ExportStats = args[5]

        async def gen() -> AsyncIterator[tuple[str, ...]]:
            for row in rows:
                stats.rows += 1
                yield row

        return gen()

    monkeypatch.setattr(exports, "iter_contact_rows", fake)


def test_cabecalhos_e_corpo(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake(monkeypatch, [ROW], [])

    resposta = _post({"kind": "CONTACTS"})

    assert resposta.status_code == 200
    assert resposta.headers["content-type"] == "text/csv; charset=utf-8"
    assert resposta.headers["content-disposition"] == (
        'attachment; filename="contacts-20261222T120000Z.csv"'
    )
    assert resposta.headers["cache-control"] == "no-store"
    assert "content-length" not in resposta.headers
    linhas = resposta.content.decode().split("\r\n")
    assert len(linhas) == 3
    assert linhas[2] == ""


def test_gerador_vazio_so_cabecalho(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake(monkeypatch, [], [])

    resposta = _post({"kind": "CONTACTS"})

    assert resposta.content.decode().count("\r\n") == 1


def test_request_vira_filtros(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []
    _fake(monkeypatch, [], seen)

    _post({"kind": "CONTACTS", "types": ["EMAIL"], "origins": ["SITE"], "min_score": 7})
    _post({"kind": "CONTACTS"})

    filtros: ContactExportFilters = seen[0][4]
    assert filtros.types == frozenset({ContactType.EMAIL})
    assert filtros.origins == frozenset({ContactOrigin.SITE})
    assert filtros.departments is None
    assert filtros.min_score == 7
    assert seen[1][4].types is None
    assert Department  # enum importado só para o tipo dos filtros


def test_falha_apos_primeira_linha_loga_e_propaga(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fake(*args: Any, **kwargs: Any) -> AsyncIterator[tuple[str, ...]]:
        async def gen() -> AsyncIterator[tuple[str, ...]]:
            yield ROW
            raise RuntimeError("falha")

        return gen()

    monkeypatch.setattr(exports, "iter_contact_rows", fake)
    caplog.set_level(logging.INFO)

    with pytest.raises(RuntimeError):
        _post({"kind": "CONTACTS"})

    eventos = [r.getMessage() for r in caplog.records]
    assert "export.failed" in eventos
    assert "export.completed" not in eventos


def test_logs_started_e_completed_sem_contato(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _fake(monkeypatch, [("a@b.com",) * len(ROW)], [])
    caplog.set_level(logging.INFO)

    _post({"kind": "CONTACTS", "types": ["EMAIL"]})

    registros = {r.getMessage(): r for r in caplog.records}
    assert registros["export.started"].__dict__["kind"] == "CONTACTS"
    assert registros["export.started"].__dict__["request_id"]
    assert registros["export.completed"].__dict__["rows"] == 1
    assert "excluded" in registros["export.completed"].__dict__
    assert "duration_ms" in registros["export.completed"].__dict__
    assert "a@b.com" not in json.dumps([r.__dict__ for r in caplog.records], default=str)


def test_import_inexistente_404_antes_do_primeiro_byte(monkeypatch: pytest.MonkeyPatch) -> None:
    async def sem_import(*_a: Any, **_k: Any) -> None:
        return None

    monkeypatch.setattr(exports, "get_import", sem_import)
    _fake(monkeypatch, [ROW], [])

    from app.api.errors import ApiError

    with pytest.raises(ApiError) as info:
        _post({"kind": "CONTACTS", "import_id": str(uuid4())})

    assert info.value.code == "API_IMPORT_NOT_FOUND"


def test_request_id_do_log_e_o_da_resposta(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _fake(monkeypatch, [ROW], [])
    caplog.set_level(logging.INFO)

    resposta = _post_com_rota({"kind": "CONTACTS"})

    rid = resposta.headers["X-Request-ID"]
    por_evento = {r.getMessage(): r for r in caplog.records}
    assert por_evento["export.started"].__dict__["request_id"] == rid
    assert por_evento["export.completed"].__dict__["request_id"] == rid
    assert por_evento["api.request"].__dict__["request_id"] == rid
