"""Rota de importação (spec 08, §5.2 bloco 2, R4)."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, BinaryIO
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from app.api.post_import import PostImportResult
from app.api.router import build_router_with
from app.api.routes import imports as imports_route
from app.api.routes.imports import build_import_response
from app.api.services import ApiServices
from app.core.errors import PermanentError
from app.core.logging import JsonFormatter
from app.core.settings import Settings
from app.domain.enums import ImportKind, ImportStatus
from app.domain.models import ImportSummary
from tests.unit.t8._dubles import FakeSessionFactory, make_deps

CHAVE = "chave-de-teste-0123456789abcdef0123"
IMPORT_ID = UUID("11111111-2222-4333-8444-555555555555")
AGORA = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
H = {"X-API-Key": CHAVE}
CSV = b"cnpj\n11222333000181\n"


def _linha(report: list[dict[str, Any]], rejected: int) -> SimpleNamespace:
    return SimpleNamespace(
        id=IMPORT_ID,
        kind=ImportKind.COMPANIES,
        status=ImportStatus.COMPLETED,
        filename="a.csv",
        sha256="a" * 64,
        rejected_count=rejected,
        rejected_report=report,
        created_at=AGORA,
    )


def _resumo(rejected: int, already: bool = False) -> ImportSummary:
    return ImportSummary(
        import_id=IMPORT_ID,
        row_count=rejected + 2,
        accepted_count=2,
        rejected_count=rejected,
        already_imported=already,
    )


def _itens(n: int) -> list[dict[str, Any]]:
    return [{"line": i + 2, "reason": "CNPJ_FORMAT", "extra": "x@y.com"} for i in range(n)]


def test_resposta_corta_em_mil_e_marca_truncado() -> None:
    r = build_import_response(_resumo(1500), _linha(_itens(1500), 1500))
    assert len(r.rejected_report) == 1000
    assert r.rejected_report_truncated is True


def test_rejeitadas_acima_do_gravado_marca_truncado() -> None:
    r = build_import_response(_resumo(10_050), _linha(_itens(10_000), 10_050))
    assert len(r.rejected_report) == 1000
    assert r.rejected_report_truncated is True


def test_sem_corte_nao_marca_truncado() -> None:
    r = build_import_response(_resumo(3, already=True), _linha(_itens(3), 3))
    assert r.rejected_report_truncated is False
    assert r.already_imported is True
    assert r.row_count == 5
    assert r.import_id == IMPORT_ID
    assert r.sha256 == "a" * 64
    for item in r.rejected_report:
        assert set(item.model_dump()) == {"line", "reason"}


class Importador:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.erro: Exception | None = None
        self.streams: list[BinaryIO] = []

    def fazer(self, kind: str) -> Any:
        async def _importa(deps: Any, *, stream: BinaryIO, filename: str) -> ImportSummary:
            self.calls.append((kind, filename))
            self.streams.append(stream)
            if self.erro is not None:
                raise self.erro
            return _resumo(0)

        return _importa


@pytest.fixture
def importador(monkeypatch: pytest.MonkeyPatch) -> Importador:
    imp = Importador()

    async def get_import(session: Any, import_id: UUID) -> SimpleNamespace:
        return _linha([], 0)

    monkeypatch.setattr(imports_route.imports_repo, "get_import", get_import)
    return imp


class PosImportacao:
    """Dublê de `after_companies_import` (R4 item 8): anota as chamadas e o conteúdo lido."""

    def __init__(self) -> None:
        self.calls: list[UUID] = []
        self.conteudos: list[bytes] = []
        self.erro: Exception | None = None
        self.carregou = True

    async def __call__(self, deps: Any, *, import_id: UUID, stream: BinaryIO) -> PostImportResult:
        self.calls.append(import_id)
        self.conteudos.append(stream.read())
        if self.erro is not None:
            raise self.erro
        return PostImportResult(registry_loaded=self.carregou)


def _nao_carrega(deps: Any, *, import_id: UUID, stream: BinaryIO) -> Any:
    async def _nada() -> PostImportResult:
        return PostImportResult(registry_loaded=False)

    return _nada()


def _client(imp: Importador, pos: PosImportacao | None = None) -> httpx.AsyncClient:
    settings = Settings(_env_file=None, api_key=CHAVE)  # type: ignore[arg-type]
    deps = make_deps(settings=settings, session_factory=FakeSessionFactory())
    services = ApiServices(
        import_companies=imp.fazer("COMPANIES"),
        import_review_decisions=imp.fazer("REVIEW_DECISIONS"),
        after_companies_import=pos if pos is not None else _nao_carrega,
    )
    app = FastAPI()
    app.include_router(build_router_with(deps, services), prefix="/api/v1")
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://t/api/v1")


async def _envia(
    imp: Importador,
    kind: str = "COMPANIES",
    nome: str = "a.csv",
    pos: PosImportacao | None = None,
) -> httpx.Response:
    async with _client(imp, pos) as c:
        return await c.post(
            "/imports", headers=H, files={"file": (nome, CSV, "text/csv")}, data={"kind": kind}
        )


@pytest.mark.parametrize("kind", ["COMPANIES", "REVIEW_DECISIONS"])
async def test_kind_escolhe_o_importador(importador: Importador, kind: str) -> None:
    r = await _envia(importador, kind)
    assert r.status_code == 201
    assert [k for k, _ in importador.calls] == [kind]
    assert set(r.json()["rejected_report"]) == set()


async def test_importador_recebe_nome_saneado(importador: Importador) -> None:
    r = await _envia(importador, nome="../../etc/base de clientes.csv")
    assert r.status_code == 201
    assert importador.calls == [("COMPANIES", "base_de_clientes.csv")]


async def test_erro_import_vira_422_com_codigo(importador: Importador) -> None:
    importador.erro = PermanentError("", error_code="IMPORT_TOO_MANY_ROWS")
    r = await _envia(importador)
    assert r.status_code == 422
    assert r.json()["code"] == "IMPORT_TOO_MANY_ROWS"


async def test_outro_erro_vira_500(importador: Importador) -> None:
    importador.erro = PermanentError("", error_code="OUTRO")
    r = await _envia(importador)
    assert r.status_code == 500
    assert r.json()["code"] == "API_INTERNAL_ERROR"


@pytest.mark.parametrize("erro", [None, PermanentError("", error_code="IMPORT_X")])
async def test_arquivo_do_upload_e_fechado(importador: Importador, erro: Exception | None) -> None:
    importador.erro = erro
    await _envia(importador)
    assert importador.streams
    assert all(s.closed for s in importador.streams)


async def test_muitos_arquivos_vira_422(importador: Importador) -> None:
    arquivos = [("file", (f"{i}.csv", CSV, "text/csv")) for i in range(20)]
    async with _client(importador) as c:
        r = await c.post("/imports", headers=H, files=arquivos, data={"kind": "COMPANIES"})
    assert r.status_code == 422
    assert r.json()["code"] == "API_VALIDATION_ERROR"
    assert importador.calls == []


async def test_erros_de_campo_tem_loc(importador: Importador) -> None:
    async with _client(importador) as c:
        r = await c.post("/imports", headers=H, files={"kind": (None, "X")})
    locs = [e["loc"] for e in r.json()["errors"]]
    assert ["body", "file"] in locs
    assert ["body", "kind"] in locs


async def test_log_sem_nome_original(
    importador: Importador, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    await _envia(importador, nome="joao@empresa.com.br.csv")
    mensagens = [r for r in caplog.records if r.getMessage() == "import.uploaded"]
    assert len(mensagens) == 1
    assert "joao" not in repr(mensagens[0].__dict__)
    assert "joao" not in caplog.text


def _linha_com_status(status: ImportStatus) -> SimpleNamespace:
    linha = _linha([], 0)
    linha.status = status
    return linha


async def test_empresas_completas_acionam_a_pos_importacao_com_o_upload(
    importador: Importador,
) -> None:
    pos = PosImportacao()
    pos.carregou = True

    r = await _envia(importador, pos=pos)

    assert r.status_code == 201
    assert r.json()["registry_loaded"] is True
    assert pos.calls == [IMPORT_ID]
    assert pos.conteudos == [CSV]


async def test_decisoes_de_revisao_nao_acionam_a_pos_importacao(importador: Importador) -> None:
    pos = PosImportacao()

    r = await _envia(importador, "REVIEW_DECISIONS", pos=pos)

    assert r.status_code == 201
    assert r.json()["registry_loaded"] is False
    assert pos.calls == []


async def test_importacao_que_nao_ficou_completa_nao_aciona_a_pos_importacao(
    importador: Importador, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def get_import(session: Any, import_id: UUID) -> SimpleNamespace:
        return _linha_com_status(ImportStatus.FAILED)

    monkeypatch.setattr(imports_route.imports_repo, "get_import", get_import)
    pos = PosImportacao()

    r = await _envia(importador, pos=pos)

    assert r.status_code == 201
    assert r.json()["registry_loaded"] is False
    assert pos.calls == []


async def test_erro_da_pos_importacao_nao_derruba_a_importacao(
    importador: Importador, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    pos = PosImportacao()
    pos.erro = PermanentError("", error_code="REGISTRY_SNAPSHOT_INVALID")

    r = await _envia(importador, pos=pos)

    assert r.status_code == 201
    assert r.json()["registry_loaded"] is False
    registros = [x for x in caplog.records if x.getMessage() == "import.post_import_failed"]
    assert len(registros) == 1
    linha = json.loads(JsonFormatter().format(registros[0]))  # o que vai para o log de verdade
    assert linha["error_code"] == "REGISTRY_SNAPSHOT_INVALID"
    assert linha["import_id"] == str(IMPORT_ID)


async def test_erro_sem_codigo_registra_o_tipo_sem_a_mensagem(
    importador: Importador, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    pos = PosImportacao()
    pos.erro = RuntimeError("segredo-do-arquivo")

    r = await _envia(importador, pos=pos)

    assert r.status_code == 201
    registros = [x for x in caplog.records if x.getMessage() == "import.post_import_failed"]
    linha_crua = JsonFormatter().format(registros[0])  # sem traceback nem mensagem
    assert json.loads(linha_crua)["exc_type"] == "RuntimeError"
    assert "error_code" not in json.loads(linha_crua)
    assert "segredo-do-arquivo" not in linha_crua


async def test_sucesso_registra_import_post_import(
    importador: Importador, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    pos = PosImportacao()

    await _envia(importador, pos=pos)

    registros = [x for x in caplog.records if x.getMessage() == "import.post_import"]
    assert len(registros) == 1
    assert registros[0].__dict__["registry_loaded"] is True
