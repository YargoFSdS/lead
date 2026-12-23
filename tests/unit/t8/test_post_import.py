"""Carga do cadastro depois da importação de empresas (spec 08, R4 item 8). Sem banco."""

from __future__ import annotations

import dataclasses
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from app.api import post_import
from app.api.post_import import PostImportResult, after_companies_import
from app.core.clock import FrozenClock
from app.core.errors import PermanentError
from app.domain.models import RegistryLoadSummary
from app.services.registry.errors import (
    REGISTRY_FILES_MISSING,
    REGISTRY_SNAPSHOT_INVALID,
    RegistryLoadError,
)
from tests.unit.t8._dubles import make_deps

IMPORT_ID = UUID("11111111-2222-4333-8444-555555555555")
CONTEUDO = b"cnpj,razao_social\n11222333000181,Alfa\n"


def _sumiu(caminho: str) -> bool:
    return not os.path.exists(caminho)


class Carga:
    """Dublê de `load_registry`: anota o diretório e o conteúdo que recebeu."""

    def __init__(self) -> None:
        self.calls: list[tuple[Path, str]] = []
        self.conteudos: list[bytes] = []
        self.erro: Exception | None = None
        self.lidos: int = 1

    async def __call__(self, deps: Any, *, directory: Path, snapshot: str) -> RegistryLoadSummary:
        self.calls.append((directory, snapshot))
        self.conteudos.append((directory / "lista.csv").read_bytes())
        if self.erro is not None:
            raise self.erro
        return RegistryLoadSummary(
            snapshot=snapshot, files_read=self.lidos, rows_scanned=2, rows_matched=1
        )


@pytest.fixture
def carga(monkeypatch: pytest.MonkeyPatch) -> Carga:
    dublê = Carga()
    monkeypatch.setattr(post_import, "load_registry", dublê)
    return dublê


def _deps(agora: datetime | None = None) -> Any:
    deps = make_deps()
    if agora is None:
        return deps
    return dataclasses.replace(deps, clock=FrozenClock(agora))


async def test_copia_o_fluxo_para_lista_csv_e_carrega_o_cadastro(carga: Carga) -> None:
    import io

    resultado = await after_companies_import(
        _deps(), import_id=IMPORT_ID, stream=io.BytesIO(CONTEUDO)
    )

    assert resultado == PostImportResult(registry_loaded=True)
    assert carga.conteudos == [CONTEUDO]


async def test_snapshot_e_o_mes_em_utc(carga: Carga) -> None:
    import io

    fuso = timezone(timedelta(hours=-3))
    agora = datetime(2026, 12, 31, 22, 0, tzinfo=fuso)  # 2027-01-01 em UTC

    await after_companies_import(_deps(agora), import_id=IMPORT_ID, stream=io.BytesIO(CONTEUDO))

    assert [snapshot for _, snapshot in carga.calls] == ["2027-01"]


async def test_lista_nao_reconhecida_devolve_falso(carga: Carga) -> None:
    import io

    carga.erro = RegistryLoadError(REGISTRY_FILES_MISSING)

    resultado = await after_companies_import(
        _deps(), import_id=IMPORT_ID, stream=io.BytesIO(CONTEUDO)
    )

    assert resultado == PostImportResult(registry_loaded=False)


async def test_carga_sem_arquivo_lido_devolve_falso(carga: Carga) -> None:
    import io

    carga.lidos = 0

    resultado = await after_companies_import(
        _deps(), import_id=IMPORT_ID, stream=io.BytesIO(CONTEUDO)
    )

    assert resultado == PostImportResult(registry_loaded=False)


async def test_outro_erro_da_carga_propaga(carga: Carga) -> None:
    import io

    carga.erro = RegistryLoadError(REGISTRY_SNAPSHOT_INVALID)

    with pytest.raises(PermanentError):
        await after_companies_import(_deps(), import_id=IMPORT_ID, stream=io.BytesIO(CONTEUDO))


async def test_diretorio_temporario_some_depois_da_chamada(
    carga: Carga, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import tempfile

    capturados: list[str] = []
    real = tempfile.TemporaryDirectory

    def captura(*args: Any, **kwargs: Any) -> Any:
        diretorio = real(*args, **kwargs)
        capturados.append(diretorio.name)
        return diretorio

    monkeypatch.setattr(post_import.tempfile, "TemporaryDirectory", captura)
    carga.erro = RegistryLoadError(REGISTRY_SNAPSHOT_INVALID)

    with pytest.raises(PermanentError):
        await after_companies_import(_deps(), import_id=IMPORT_ID, stream=io.BytesIO(CONTEUDO))

    assert len(capturados) == 1
    assert _sumiu(capturados[0])


def test_post_import_result_e_imutavel() -> None:
    resultado = PostImportResult(registry_loaded=True)

    with pytest.raises(dataclasses.FrozenInstanceError):
        resultado.registry_loaded = False  # type: ignore[misc]
