"""ProblemRoute: o que é transversal (spec 08, §5.1, R1, R2, R11, §10)."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.api import route_class
from app.api.errors import api_error
from app.api.route_class import body_limit, make_problem_route, resolve_request_id
from app.core.errors import PermanentError
from app.core.logging import JsonFormatter
from app.core.settings import Settings
from app.domain import constants
from tests.unit.t8._dubles import make_deps

CHAVE = "chave-de-teste-0123456789abcdef0123"
RID = "3f2b8c1e-7a55-4c0e-9a57-0d6c1c2b9e11"
JOB = "11111111-2222-4333-8444-555555555555"
UUID4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
PROTEGIDOS = {"X-Request-ID", "Cache-Control", "X-Content-Type-Options"}


class Corpo(BaseModel):
    a: int


class Estado:
    def __init__(self) -> None:
        self.chamadas = 0


def _app(estado: Estado, chave: str = CHAVE) -> FastAPI:
    settings = Settings(_env_file=None, api_key=chave)  # type: ignore[arg-type]
    router = APIRouter(route_class=make_problem_route(make_deps(settings=settings)))

    @router.get("/health", name="health")
    async def health() -> dict[str, str]:
        estado.chamadas += 1
        return {"status": "ok"}

    @router.get("/jobs/{job_id}", name="get_job")
    async def get_job(job_id: uuid.UUID) -> dict[str, str]:
        estado.chamadas += 1
        if str(job_id).startswith("00000000"):
            raise api_error("API_JOB_NOT_FOUND")
        return {"id": str(job_id)}

    @router.post("/jobs", name="create_job")
    async def create_job(corpo: Corpo) -> dict[str, int]:
        estado.chamadas += 1
        return {"a": corpo.a}

    @router.post("/raw", name="raw")
    async def raw(request: Request) -> dict[str, int]:
        estado.chamadas += 1
        return {"n": len(await request.body())}

    @router.post("/imports", name="create_import")
    async def create_import(request: Request) -> dict[str, int]:
        estado.chamadas += 1
        return {"n": len(await request.body())}

    @router.get("/state-id", name="state_id")
    async def state_id(request: Request) -> dict[str, str]:
        return {"id": request.state.request_id}

    @router.get("/boom", name="boom")
    async def boom() -> None:
        raise RuntimeError("senha=segredo")

    @router.get("/perm", name="perm")
    async def perm() -> None:
        raise PermanentError("segredo-na-mensagem-xyz", error_code="X_Y")

    @router.get("/stream", name="stream")
    async def stream() -> StreamingResponse:
        async def gen() -> AsyncIterator[bytes]:
            yield b"a,b\n"

        return StreamingResponse(gen(), media_type="text/csv")

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    return app


@pytest.fixture
def estado() -> Estado:
    return Estado()


@pytest.fixture
def client(estado: Estado) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=_app(estado), raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://t/api/v1")


H = {"X-API-Key": CHAVE}


@pytest.mark.parametrize("valor", [RID, "abcdefgh", "A" * 64])
def test_request_id_valido_e_mantido(valor: str) -> None:
    assert resolve_request_id(valor) == valor


@pytest.mark.parametrize("valor", ["=cmd|' /C calc'!A0", None, "curto", "a" * 65, "", "abcdefgh\n"])
def test_request_id_invalido_vira_uuid4(valor: str | None) -> None:
    novo = resolve_request_id(valor)
    assert UUID4.match(novo)
    assert novo != valor


def test_body_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    assert body_limit("create_import") == constants.MAX_UPLOAD_BYTES + 4096
    assert body_limit("create_job") == constants.MAX_JSON_BODY_BYTES
    monkeypatch.setattr(constants, "MAX_UPLOAD_BYTES", 1024)
    assert body_limit("create_import") == 5120


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": ""}, {"X-API-Key": "errada"}])
async def test_sem_chave_ou_errada_401_identico(
    client: httpx.AsyncClient, estado: Estado, headers: dict[str, str]
) -> None:
    r = await client.get(f"/jobs/{JOB}", headers=headers)
    assert r.status_code == 401
    assert r.headers["content-type"] == "application/problem+json"
    corpo = r.json()
    assert corpo["code"] == "API_UNAUTHORIZED"
    assert corpo["request_id"] == r.headers["X-Request-ID"]
    corpo.pop("request_id")
    r2 = await client.get(f"/jobs/{JOB}", headers={"X-API-Key": "outra"})
    outro = r2.json()
    outro.pop("request_id")
    assert corpo == outro
    assert estado.chamadas == 0


async def test_health_sem_chave(client: httpx.AsyncClient) -> None:
    r = await client.get("/health")
    assert r.status_code == 200


async def test_chave_errada_com_json_invalido_da_401(client: httpx.AsyncClient) -> None:
    r = await client.post("/jobs", content=b"{nao", headers={"Content-Type": "application/json"})
    assert r.status_code == 401


async def test_chave_vazia_configurada_recusa_tudo(estado: Estado) -> None:
    transport = httpx.ASGITransport(app=_app(estado, chave=""), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t/api/v1") as c:
        assert (await c.get(f"/jobs/{JOB}", headers={"X-API-Key": ""})).status_code == 401


@pytest.mark.parametrize(
    ("metodo", "caminho", "extra", "status"),
    [
        ("GET", "/health", {}, 200),
        ("GET", f"/jobs/{JOB}", {}, 200),
        ("GET", f"/jobs/{JOB}", {"X-API-Key": "x"}, 401),
        ("GET", "/jobs/xx", {}, 422),
        ("GET", "/boom", {}, 500),
        ("GET", "/stream", {}, 200),
    ],
)
async def test_cabecalhos_em_toda_resposta(
    client: httpx.AsyncClient, metodo: str, caminho: str, extra: dict[str, str], status: int
) -> None:
    headers = {**H, **extra}
    r = await client.request(metodo, caminho, headers=headers)
    assert r.status_code == status
    assert UUID4.match(r.headers["X-Request-ID"])
    assert r.headers["Cache-Control"] == "no-store"
    assert r.headers["X-Content-Type-Options"] == "nosniff"


async def test_request_id_recebido_volta_no_cabecalho_e_no_problema(
    client: httpx.AsyncClient,
) -> None:
    r = await client.get(f"/jobs/{JOB}", headers={"X-Request-ID": RID})
    assert r.headers["X-Request-ID"] == RID
    r = await client.get("/jobs/xx", headers={**H, "X-Request-ID": RID})
    assert r.json()["request_id"] == RID == r.headers["X-Request-ID"]


async def test_content_length_acima_do_limite_413(
    client: httpx.AsyncClient, estado: Estado
) -> None:
    corpo = b"x" * (constants.MAX_JSON_BODY_BYTES + 1)
    r = await client.post("/raw", content=corpo, headers=H)
    assert r.status_code == 413
    assert r.json()["code"] == "API_PAYLOAD_TOO_LARGE"
    assert estado.chamadas == 0
    assert r.headers["Cache-Control"] == "no-store"


async def test_413_vem_depois_da_autenticacao(client: httpx.AsyncClient) -> None:
    corpo = b"x" * (constants.MAX_JSON_BODY_BYTES + 1)
    r = await client.post("/raw", content=corpo)
    assert r.status_code == 401


async def _blocos(total: int) -> AsyncIterator[bytes]:
    restante = total
    while restante > 0:
        n = min(1000, restante)
        yield b"x" * n
        restante -= n


async def test_corpo_em_blocos_acima_do_limite_413(client: httpx.AsyncClient) -> None:
    r = await client.post("/raw", content=_blocos(constants.MAX_JSON_BODY_BYTES + 1), headers=H)
    assert r.status_code == 413
    assert r.json()["code"] == "API_PAYLOAD_TOO_LARGE"


async def test_corpo_em_blocos_acima_do_limite_com_modelo_413(client: httpx.AsyncClient) -> None:
    r = await client.post(
        "/jobs",
        content=_blocos(constants.MAX_JSON_BODY_BYTES + 1),
        headers={**H, "Content-Type": "application/json"},
    )
    assert r.status_code == 413


async def test_exatamente_no_limite_passa(client: httpx.AsyncClient) -> None:
    n = constants.MAX_JSON_BODY_BYTES
    r = await client.post("/raw", content=_blocos(n), headers=H)
    assert (r.status_code, r.json()) == (200, {"n": n})
    r = await client.post("/raw", content=b"x" * n, headers=H)
    assert r.status_code == 200


async def test_limite_do_upload_e_maior(client: httpx.AsyncClient) -> None:
    n = constants.MAX_JSON_BODY_BYTES + 10
    r = await client.post("/imports", content=b"x" * n, headers=H)
    assert r.status_code == 200


async def test_excecao_qualquer_vira_500_sem_vazar(client: httpx.AsyncClient) -> None:
    r = await client.get("/boom", headers=H)
    assert r.status_code == 500
    assert r.json()["code"] == "API_INTERNAL_ERROR"
    assert "segredo" not in r.text


async def test_api_error_do_handler_vira_404(client: httpx.AsyncClient) -> None:
    r = await client.get("/jobs/00000000-0000-4000-8000-000000000000", headers=H)
    assert r.status_code == 404
    assert r.json()["code"] == "API_JOB_NOT_FOUND"


async def test_parametro_de_caminho_invalido_422_com_errors(client: httpx.AsyncClient) -> None:
    r = await client.get("/jobs/xx", headers=H)
    assert r.status_code == 422
    assert r.json()["code"] == "API_VALIDATION_ERROR"
    assert r.json()["errors"][0]["loc"] == ["path", "job_id"]


async def test_json_invalido_com_chave_certa_400(client: httpx.AsyncClient) -> None:
    r = await client.post(
        "/jobs", content=b"{nao", headers={**H, "Content-Type": "application/json"}
    )
    assert r.status_code == 400
    assert r.json()["code"] == "API_MALFORMED_REQUEST"


async def test_streaming_passa_com_cabecalhos(client: httpx.AsyncClient) -> None:
    r = await client.get("/stream", headers=H)
    assert r.text == "a,b\n"
    assert "content-length" not in r.headers


def _records(caplog: pytest.LogCaptureFixture, msg: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() == msg]


async def test_log_api_request_com_rota_modelo(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        r = await client.get(f"/jobs/{JOB}", headers=H)
    [rec] = _records(caplog, "api.request")
    assert rec.request_id == r.headers["X-Request-ID"]  # type: ignore[attr-defined]
    assert rec.method == "GET"  # type: ignore[attr-defined]
    assert rec.route == "/jobs/{job_id}"  # type: ignore[attr-defined]
    assert rec.status == 200  # type: ignore[attr-defined]
    assert rec.duration_ms >= 0  # type: ignore[attr-defined]
    own = [r for r in caplog.records if r.name == "app.api.route_class"]
    assert all(JOB not in str(vars(r)) for r in own)
    assert _records(caplog, "api.auth_failed") == []


async def test_log_401_tem_auth_failed_e_nao_vaza_chave(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        r = await client.get(f"/jobs/{JOB}", headers={"X-API-Key": "recebida-secreta-123"})
    [falha] = _records(caplog, "api.auth_failed")
    [req] = _records(caplog, "api.request")
    assert falha.request_id == req.request_id == r.headers["X-Request-ID"]  # type: ignore[attr-defined]
    assert falha.route == "/jobs/{job_id}"  # type: ignore[attr-defined]
    assert req.status == 401  # type: ignore[attr-defined]
    own = str([vars(r) for r in caplog.records if r.name == "app.api.route_class"])
    assert "recebida-secreta-123" not in own
    assert CHAVE not in own


def test_constantes_publicas() -> None:
    assert frozenset({"health", "fallback"}) == route_class.PUBLIC_ROUTES
    assert route_class.UPLOAD_ENVELOPE_SLACK == 4096


async def test_request_id_fica_em_request_state(client: httpx.AsyncClient) -> None:
    r = await client.get("/state-id", headers={**H, "X-Request-ID": RID})
    assert r.json() == {"id": RID}
    r2 = await client.get("/state-id", headers=H)
    assert r2.json() == {"id": r2.headers["X-Request-ID"]}


async def test_erro_500_loga_api_error_com_tipo_e_codigo_sem_mensagem(
    client: httpx.AsyncClient,
) -> None:
    import io

    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(JsonFormatter())
    log = logging.getLogger("app.api.route_class")
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    try:
        r = await client.get("/perm", headers=H)
    finally:
        log.removeHandler(handler)
    assert r.status_code == 500
    saida = buf.getvalue()
    assert "segredo-na-mensagem-xyz" not in saida
    import json

    linhas = [json.loads(x) for x in saida.splitlines()]
    [erro] = [x for x in linhas if x["event"] == "api.error"]
    assert erro["error_code"] == "X_Y"
    assert erro["exc_type"] == "PermanentError"
    assert erro["request_id"] == r.headers["X-Request-ID"]
    assert erro["route"] == "/perm"
