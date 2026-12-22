"""Testes com banco do runner da importação que não são cenário (T1-15 em diante)."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.deps import Deps
from app.domain.enums import ImportKind, ImportStatus
from app.domain.models import ImportSummary
from app.repositories.models import CompanyRow, ImportRow
from app.services.ingestion import errors, runner
from app.services.ingestion.errors import ImportFileError
from app.services.ingestion.runner import run_companies_import

BAD = b"razao_social;cidade\nEmpresa Ficticia;Itu\n"  # sem a coluna cnpj


@pytest.fixture
def tmpdir_vazio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    pasta = tmp_path / "tmp"
    pasta.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(pasta))
    return pasta


def _importar(run: Callable[..., Any], deps: Deps, path: Path, filename: str) -> None:
    async def go() -> None:
        with path.open("rb") as stream:
            await run_companies_import(deps, stream=stream, filename=filename)

    run(go())


def _linhas(run: Callable[..., Any], session: AsyncSession) -> list[ImportRow]:
    async def q() -> list[ImportRow]:
        rows = await session.execute(select(ImportRow).execution_options(populate_existing=True))
        return list(rows.scalars())

    return run(q())


def test_defeito_de_cabecalho_grava_failed_e_sobrevive(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    arq = tmp_path / "ruim.csv"
    arq.write_bytes(BAD)
    with pytest.raises(ImportFileError) as exc:
        _importar(run, deps, arq, "ruim.csv")
    assert exc.value.code == errors.IMPORT_MISSING_REQUIRED_COLUMN
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.FAILED
    assert (linha.row_count, linha.accepted_count, linha.rejected_count) == (0, 0, 0)
    assert linha.rejected_report == [{"line": 0, "reason": errors.IMPORT_MISSING_REQUIRED_COLUMN}]
    assert linha.kind == ImportKind.COMPANIES


def test_mesmo_arquivo_defeituoso_duas_vezes_uma_linha(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    arq = tmp_path / "ruim.csv"
    arq.write_bytes(BAD)
    for _ in range(2):
        with pytest.raises(ImportFileError):
            _importar(run, deps, arq, "ruim.csv")
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.FAILED


def test_filename_usa_so_o_nome_base(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    arq = tmp_path / "ruim.csv"
    arq.write_bytes(BAD)
    with pytest.raises(ImportFileError):
        _importar(run, deps, arq, "/a/b/base.csv")
    (linha,) = _linhas(run, db_session)
    assert linha.filename == "base.csv"


def test_sha256_de_arquivo_de_tres_mib(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    conteudo = BAD + b"x" * (3 * 1024 * 1024)
    arq = tmp_path / "grande.csv"
    arq.write_bytes(conteudo)
    with pytest.raises(ImportFileError):
        _importar(run, deps, arq, "grande.csv")
    (linha,) = _linhas(run, db_session)
    assert linha.sha256 == hashlib.sha256(conteudo).hexdigest()


def test_temporario_apagado_e_com_permissao_0600(
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    tmpdir_vazio: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modos: list[int] = []
    real = __import__("app.services.ingestion.runner", fromlist=["x"]).open_companies_csv

    def espiao(path: Path) -> Any:
        modos.append(stat.S_IMODE(os.stat(path).st_mode))
        return real(path)

    monkeypatch.setattr("app.services.ingestion.runner.open_companies_csv", espiao)
    arq = tmp_path / "ruim.csv"
    arq.write_bytes(BAD)
    with pytest.raises(ImportFileError):
        _importar(run, deps, arq, "ruim.csv")
    assert modos == [0o600]
    assert list(tmpdir_vazio.iterdir()) == []


def test_log_import_failed_com_codigo_e_sem_conteudo(
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    tmpdir_vazio: Path,
    log_lines: list[str],
) -> None:
    arq = tmp_path / "ruim.csv"
    arq.write_bytes(BAD)
    with pytest.raises(ImportFileError):
        _importar(run, deps, arq, "ruim.csv")
    falhas = [json.loads(x) for x in log_lines if '"import.failed"' in x]
    assert len(falhas) == 1
    assert falhas[0]["error_code"] == errors.IMPORT_MISSING_REQUIRED_COLUMN
    assert not any("Empresa Ficticia" in x for x in log_lines)


# ---------------------------------------------------------------- T1-16: laço de lotes

CNPJ_A = "11222333000181"
GOOD = f"cnpj;razao_social;cidade\n{CNPJ_A};Empresa Ficticia Alfa;Itu\n".encode()


def _importar_resumo(
    run: Callable[..., Any], deps: Deps, path: Path, filename: str = "ok.csv"
) -> ImportSummary:
    async def go() -> ImportSummary:
        with path.open("rb") as stream:
            return await run_companies_import(deps, stream=stream, filename=filename)

    return cast(ImportSummary, run(go()))


def _completed(log_lines: list[str]) -> dict[str, Any]:
    feitos = [json.loads(x) for x in log_lines if '"import.completed"' in x]
    assert feitos
    return cast(dict[str, Any], feitos[-1])


def test_reenvio_de_arquivo_completed_nao_regrava(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    arq = tmp_path / "ok.csv"
    arq.write_bytes(GOOD)
    primeiro = _importar_resumo(run, deps, arq)
    assert primeiro.already_imported is False

    async def stamp() -> Any:
        r = await db_session.execute(
            select(CompanyRow.updated_at).execution_options(populate_existing=True)
        )
        return r.scalars().all()

    antes = run(stamp())
    segundo = _importar_resumo(run, deps, arq)
    assert segundo.already_imported is True
    assert segundo.import_id == primeiro.import_id
    assert (segundo.row_count, segundo.accepted_count, segundo.rejected_count) == (1, 1, 0)
    assert run(stamp()) == antes


def test_importacao_processing_e_reprocessada_ao_reenviar(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    arq = tmp_path / "ok.csv"
    arq.write_bytes(GOOD)

    async def cai(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("queda")

    with monkeypatch.context() as m:
        m.setattr(runner, "finish_import", cai)
        with pytest.raises(RuntimeError):
            _importar_resumo(run, deps, arq)
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.PROCESSING
    _importar_resumo(run, deps, arq)
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.COMPLETED


def test_relatorio_limitado_mas_contagem_total(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    arq = tmp_path / "rej.csv"
    arq.write_text("cnpj;cidade\n" + "".join(";Itu\n" for _ in range(10_001)))
    resumo = _importar_resumo(run, deps, arq, "rej.csv")
    assert resumo.rejected_count == 10_001
    (linha,) = _linhas(run, db_session)
    assert linha.rejected_count == 10_001
    assert len(linha.rejected_report) == 10_000
    assert linha.status == ImportStatus.COMPLETED


def test_temporario_apagado_em_sucesso_e_em_erro_de_gravacao(
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    tmpdir_vazio: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    arq = tmp_path / "ok.csv"
    arq.write_bytes(GOOD)
    _importar_resumo(run, deps, arq)
    assert list(tmpdir_vazio.iterdir()) == []

    async def cai(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("queda")

    outro = tmp_path / "outro.csv"
    outro.write_bytes(GOOD + b"12ABC34501DE35;Outra;Itu\n")
    monkeypatch.setattr(runner, "bulk_upsert_companies", cai)
    with pytest.raises(RuntimeError):
        _importar_resumo(run, deps, outro, "outro.csv")
    assert list(tmpdir_vazio.iterdir()) == []


def test_completed_traz_contagens_e_nao_vaza_dados(
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    tmpdir_vazio: Path,
    log_lines: list[str],
) -> None:
    arq = tmp_path / "ok.csv"
    arq.write_text(
        "cnpj;razao_social;uf;extra\n"
        f"{CNPJ_A};Empresa Ficticia Alfa CPF 123.456.789-09;XX;1\n"
        ";Sem Cnpj;SP;2\n"
    )
    _importar_resumo(run, deps, arq)
    linha = _completed(log_lines)
    assert linha["format"] == "generic"
    c = linha["counters"]
    assert c["import.rows_accepted"] == 1
    assert c["import.rows_rejected"] == 1
    assert c["import.companies_created"] == 1
    assert c["import.cpf_removed"] == 1
    assert c["import.unknown_columns"] == 1
    assert c["import.warnings.uf_invalid"] == 1
    assert "import.companies_updated" not in c
    for texto in log_lines:
        for proibido in (CNPJ_A, "Empresa Ficticia", "Sem Cnpj", "123.456.789"):
            assert proibido not in texto


def test_defeito_no_meio_do_arquivo_grava_failed_com_contagens_parciais(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    arq = tmp_path / "ok.csv"
    arq.write_bytes(GOOD + b";Sem Cnpj\n")
    real = runner.iter_batches

    def quebra(source: Any, **kw: Any) -> Iterator[list[Any]]:
        yield from real(source, **kw)
        raise ImportFileError(errors.IMPORT_CSV_PARSE_ERROR)

    monkeypatch.setattr(runner, "iter_batches", quebra)
    with pytest.raises(ImportFileError):
        _importar_resumo(run, deps, arq)
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.FAILED
    assert (linha.row_count, linha.accepted_count, linha.rejected_count) == (2, 1, 1)
    assert linha.rejected_report == [{"line": 0, "reason": errors.IMPORT_CSV_PARSE_ERROR}]
    assert list(tmpdir_vazio.iterdir()) == []
