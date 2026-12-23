"""Pós-importação com banco real (spec 08, R4 item 8): carga da T2 sobre a lista do RadarLead.

Usa a fixture de banco da suíte (`deps`, `session_factory`, `run`). Nenhuma rede.
"""

from __future__ import annotations

import io
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.api import post_import
from app.api.post_import import PostImportResult, after_companies_import
from app.domain.deps import Deps
from app.repositories.models import JobRow, RegistryRecordRow
from tests.acceptance.t8 import factories
from tests.acceptance.t8._banco import contar

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
LISTA_RADARLEAD = FIXTURES / "t1" / "radarlead" / "exemplo-SC.csv"
ARQUIVO_GENERICO = FIXTURES / "t8" / "uploads" / "empresas_pequeno.csv"
CNPJ_DA_LISTA = "11222333000181"


def _importacao_com_empresa(deps: Deps, run: Callable[..., Any], sf: Any) -> Any:
    import_id = factories.new_import(run, sf, now=deps.clock.now())
    factories.new_company(
        run,
        sf,
        now=deps.clock.now(),
        name="Barbearia Exemplo Um",
        cnpj=CNPJ_DA_LISTA,
        import_id=import_id,
    )
    return import_id


@pytest.mark.R4
def test_lista_do_radarlead_carrega_o_cadastro_e_nao_cria_job(
    deps: Deps, run: Callable[..., Any], session_factory: Any
) -> None:
    import_id = _importacao_com_empresa(deps, run, session_factory)

    resultado = run(
        after_companies_import(
            deps, import_id=import_id, stream=io.BytesIO(LISTA_RADARLEAD.read_bytes())
        )
    )

    assert resultado == PostImportResult(registry_loaded=True)
    assert contar(run, session_factory, RegistryRecordRow) >= 1
    assert contar(run, session_factory, JobRow) == 0


@pytest.mark.R4
def test_reenvio_da_mesma_lista_nao_duplica_o_cadastro(
    deps: Deps, run: Callable[..., Any], session_factory: Any
) -> None:
    import_id = _importacao_com_empresa(deps, run, session_factory)
    for _ in range(2):
        resultado = run(
            after_companies_import(
                deps, import_id=import_id, stream=io.BytesIO(LISTA_RADARLEAD.read_bytes())
            )
        )
        assert resultado.registry_loaded is True
    assert contar(run, session_factory, JobRow) == 0


@pytest.mark.R4
def test_csv_generico_nao_carrega_nada(
    deps: Deps, run: Callable[..., Any], session_factory: Any
) -> None:
    import_id = _importacao_com_empresa(deps, run, session_factory)

    resultado = run(
        after_companies_import(
            deps, import_id=import_id, stream=io.BytesIO(ARQUIVO_GENERICO.read_bytes())
        )
    )

    assert resultado == PostImportResult(registry_loaded=False)
    assert contar(run, session_factory, RegistryRecordRow) == 0
    assert contar(run, session_factory, JobRow) == 0


@pytest.mark.R4
def test_diretorio_temporario_nao_sobra_no_sucesso_nem_na_recusa(
    deps: Deps,
    run: Callable[..., Any],
    session_factory: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import_id = _importacao_com_empresa(deps, run, session_factory)
    capturados: list[str] = []
    real = tempfile.TemporaryDirectory

    def captura(*args: Any, **kwargs: Any) -> Any:
        diretorio = real(*args, **kwargs)
        capturados.append(diretorio.name)
        return diretorio

    monkeypatch.setattr(post_import.tempfile, "TemporaryDirectory", captura)

    run(
        after_companies_import(
            deps, import_id=import_id, stream=io.BytesIO(LISTA_RADARLEAD.read_bytes())
        )
    )
    run(
        after_companies_import(
            deps, import_id=import_id, stream=io.BytesIO(ARQUIVO_GENERICO.read_bytes())
        )
    )

    assert len(capturados) == 2
    assert not any(Path(caminho).exists() for caminho in capturados)
