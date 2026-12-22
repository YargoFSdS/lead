"""Testes com banco do runner da importação que não são cenário (T1-15 em diante)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import stat
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    DecidedBy,
    DomainLinkKind,
    DomainLinkStatus,
    DomainSource,
    ImportKind,
    ImportStatus,
    SuppressionReason,
)
from app.domain.models import ImportSummary
from app.repositories.company_domains import decide_link
from app.repositories.models import CompanyDomainRow, CompanyRow, ContactRow, ImportRow
from app.repositories.suppression import add_suppression
from app.repositories.types import LinkDecision
from app.services.ingestion import errors, runner
from app.services.ingestion.errors import ImportFileError
from app.services.ingestion.runner import run_companies_import, run_review_import
from tests.conftest import Fakes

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


# ---- T1-17: contatos, supressão e vínculos (R7 a R10, R12) ----

EMAIL = "contato@empresa-ficticia.example"
FONE = "(11) 99999-0001"
FONE_E164 = "+5511999990001"
LISTA_CONTATOS = (
    f"cnpj;razao_social;email;telefone\n{CNPJ_A};Empresa Ficticia Alfa;{EMAIL};{FONE}\n"
)


class _Contador:
    """Envolve o verificador de supressão e guarda cada lista recebida."""

    def __init__(self, inner: Any, erro: Exception | None = None) -> None:
        self.inner = inner
        self.erro = erro
        self.chamadas: list[list[tuple[Any, str]]] = []

    async def is_suppressed(self, contact_type: Any, normalized_value: str) -> bool:
        return cast(bool, await self.inner.is_suppressed(contact_type, normalized_value))

    async def filter_suppressed(self, items: Any) -> set[tuple[Any, str]]:
        self.chamadas.append(list(items))
        if self.erro is not None:
            raise self.erro
        return cast(set[tuple[Any, str]], await self.inner.filter_suppressed(items))


def _com_verificador(deps: Deps, verificador: Any) -> Deps:
    from dataclasses import replace

    return replace(deps, suppression=verificador)


def _contatos(run: Callable[..., Any], session: AsyncSession) -> list[ContactRow]:
    async def q() -> list[ContactRow]:
        rows = await session.execute(select(ContactRow).execution_options(populate_existing=True))
        return list(rows.scalars())

    return run(q())


def _vinculos(run: Callable[..., Any], session: AsyncSession) -> list[CompanyDomainRow]:
    async def q() -> list[CompanyDomainRow]:
        rows = await session.execute(
            select(CompanyDomainRow).execution_options(populate_existing=True)
        )
        return list(rows.scalars())

    return run(q())


def _empresas(run: Callable[..., Any], session: AsyncSession) -> list[CompanyRow]:
    async def q() -> list[CompanyRow]:
        rows = await session.execute(select(CompanyRow).execution_options(populate_existing=True))
        return list(rows.scalars())

    return run(q())


def test_filter_suppressed_uma_vez_por_lote_com_todos_os_pares(
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    tmpdir_vazio: Path,
    fakes: Any,
) -> None:
    contador = _Contador(fakes.suppression)
    arq = tmp_path / "c.csv"
    arq.write_text(LISTA_CONTATOS)
    _importar_resumo(run, _com_verificador(deps, contador), arq, "c.csv")
    assert len(contador.chamadas) == 1
    assert set(contador.chamadas[0]) == {(ContactType.EMAIL, EMAIL), (ContactType.PHONE, FONE_E164)}


def test_lote_sem_contato_nao_chama_o_verificador(
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    tmpdir_vazio: Path,
    fakes: Any,
) -> None:
    contador = _Contador(fakes.suppression)
    arq = tmp_path / "ok.csv"
    arq.write_bytes(GOOD)
    _importar_resumo(run, _com_verificador(deps, contador), arq)
    assert contador.chamadas == []


def test_erro_do_verificador_propaga_e_nada_do_lote_e_gravado(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
    fakes: Any,
) -> None:
    contador = _Contador(fakes.suppression, erro=RuntimeError("fora do ar"))
    arq = tmp_path / "c.csv"
    arq.write_text(LISTA_CONTATOS)
    with pytest.raises(RuntimeError):
        _importar_resumo(run, _com_verificador(deps, contador), arq, "c.csv")
    assert _empresas(run, db_session) == []
    assert _contatos(run, db_session) == []
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.PROCESSING


def test_contato_e_vinculo_gravados_e_contados(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
    log_lines: list[str],
) -> None:
    arq = tmp_path / "c.csv"
    arq.write_text(LISTA_CONTATOS)
    _importar_resumo(run, deps, arq, "c.csv")
    contatos = _contatos(run, db_session)
    assert {(c.type, c.normalized_value, c.origin) for c in contatos} == {
        (ContactType.EMAIL, EMAIL, ContactOrigin.IMPORT),
        (ContactType.PHONE, FONE_E164, ContactOrigin.IMPORT),
    }
    (vinculo,) = _vinculos(run, db_session)
    assert vinculo.kind == DomainLinkKind.EMAIL
    assert vinculo.source == DomainSource.IMPORT_EMAIL
    assert vinculo.status == DomainLinkStatus.CANDIDATE
    c = _completed(log_lines)["counters"]
    assert c["import.contacts_created"] == 2
    assert c["import.domain_links_proposed"] == 1
    assert "import.contacts_suppressed" not in c
    for texto in log_lines:
        for proibido in (EMAIL, FONE, FONE_E164, "empresa-ficticia.example"):
            assert proibido not in texto


def test_supressao_registrada_sem_avisar_o_verificador_barra_no_upsert(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
    log_lines: list[str],
    clock: Any,
) -> None:
    async def suprimir() -> None:
        await add_suppression(
            db_session,
            contact_type=ContactType.EMAIL,
            normalized_value=EMAIL,
            reason=SuppressionReason.OPPOSITION,
            pepper=deps.settings.pepper,
            now=clock.now(),
        )

    run(suprimir())
    arq = tmp_path / "c.csv"
    arq.write_text(LISTA_CONTATOS)
    _importar_resumo(run, deps, arq, "c.csv")
    assert [c.type for c in _contatos(run, db_session)] == [ContactType.PHONE]
    assert _vinculos(run, db_session) == []
    assert len(_empresas(run, db_session)) == 1
    c = _completed(log_lines)["counters"]
    assert c["import.contacts_suppressed"] == 1
    assert c["import.contacts_created"] == 1
    assert "import.domain_links_proposed" not in c


def test_vinculo_confirmado_continua_confirmado_ao_reimportar(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
    clock: Any,
) -> None:
    arq = tmp_path / "c.csv"
    arq.write_text(LISTA_CONTATOS)
    _importar_resumo(run, deps, arq, "c.csv")
    (vinculo,) = _vinculos(run, db_session)

    async def confirmar() -> None:
        await decide_link(
            db_session,
            LinkDecision(
                company_id=vinculo.company_id,
                domain_id=vinculo.domain_id,
                kind=DomainLinkKind.EMAIL,
                source=DomainSource.IMPORT_EMAIL,
                status=DomainLinkStatus.CONFIRMED,
                decided_by=DecidedBy.RULE,
            ),
            now=clock.now(),
        )

    run(confirmar())
    outro = tmp_path / "c2.csv"
    outro.write_text(
        f"telefone;email;razao_social;cnpj\n{FONE};{EMAIL};Empresa Ficticia Alfa;{CNPJ_A}\n"
    )
    _importar_resumo(run, deps, outro, "c2.csv")
    (depois,) = _vinculos(run, db_session)
    assert depois.status == DomainLinkStatus.CONFIRMED


def test_reimportar_contato_mantem_uma_linha_e_avanca_last_seen(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
    clock: Any,
) -> None:
    arq = tmp_path / "c.csv"
    arq.write_text(LISTA_CONTATOS)
    _importar_resumo(run, deps, arq, "c.csv")
    antes = {c.type: c.last_seen_at for c in _contatos(run, db_session)}
    clock.advance(3600)
    outro = tmp_path / "c2.csv"
    outro.write_text(
        f"telefone;email;razao_social;cnpj\n{FONE};{EMAIL};Empresa Ficticia Alfa;{CNPJ_A}\n"
    )
    _importar_resumo(run, deps, outro, "c2.csv")
    depois = _contatos(run, db_session)
    assert len(depois) == 2
    for c in depois:
        assert c.last_seen_at > antes[c.type]


# ---------------------------------------------------------------- T1-18: lista do RadarLead

LISTA_SC = Path(__file__).resolve().parents[2] / "fixtures" / "t1" / "radarlead" / "exemplo-SC.csv"


def _toda_a_base(session: AsyncSession, run: Callable[..., Any], log_lines: list[str]) -> str:
    from tests.acceptance.t1._banco import todo_texto

    return todo_texto(session, run) + "\n" + "\n".join(log_lines)


def test_lista_exemplo_sc_bate_com_os_numeros_da_fixture(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmpdir_vazio: Path,
    log_lines: list[str],
) -> None:
    resumo = _importar_resumo(run, deps, LISTA_SC, "exemplo-SC.csv")
    assert (resumo.accepted_count, resumo.rejected_count) == (9, 1)
    (linha,) = _linhas(run, db_session)
    assert linha.rejected_report == [{"line": 11, "reason": "IMPORT_CNPJ_MISSING"}]
    started = [json.loads(x) for x in log_lines if '"import.started"' in x]
    assert started[-1]["format"] == "radarlead"
    done = _completed(log_lines)
    assert done["format"] == "radarlead"
    c = done["counters"]
    assert c["import.lead_state.confirmed"] == 5
    assert c["import.lead_state.hint"] == 3
    assert c["import.lead_state.not_found"] == 1
    assert c["import.contacts_created"] == 16
    assert c["import.contacts_registry"] == 15
    assert c["import.domain_links_proposed"] == 3
    assert c["import.warnings.whatsapp_invalid"] == 1
    assert "import.unknown_columns" not in c
    contatos = _contatos(run, db_session)
    assert len(contatos) == 16
    assert sum(1 for x in contatos if x.origin == ContactOrigin.REGISTRY) == 15
    assert sum(1 for x in contatos if x.origin == ContactOrigin.IMPORT) == 1
    vinculos = _vinculos(run, db_session)
    assert len(vinculos) == 3
    assert {(v.kind, v.source, v.status) for v in vinculos} == {
        (DomainLinkKind.WEBSITE, DomainSource.INFORMED, DomainLinkStatus.CANDIDATE)
    }
    assert len({v.domain_id for v in vinculos}) == 2
    assert "NAO-LER" not in _toda_a_base(db_session, run, log_lines)


def test_lista_telefone_ja_importado_continua_com_origem_import(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    previo = tmp_path / "previo.csv"
    previo.write_text("cnpj;razao_social;telefone\n11222333000181;Empresa Previa;(48) 99999-0001\n")
    _importar_resumo(run, deps, previo, "previo.csv")
    (antes,) = _contatos(run, db_session)
    assert antes.origin == ContactOrigin.IMPORT
    _importar_resumo(run, deps, LISTA_SC, "exemplo-SC.csv")
    mesmos = [c for c in _contatos(run, db_session) if c.normalized_value == antes.normalized_value]
    assert len(mesmos) == 1
    assert mesmos[0].origin == ContactOrigin.IMPORT


def test_lista_com_coluna_extra_conta_unknown_columns(
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    tmpdir_vazio: Path,
    log_lines: list[str],
) -> None:
    linhas = LISTA_SC.read_bytes().decode("utf-8-sig").splitlines()
    extra = "\r\n".join([linhas[0] + ",Coluna Nova", *(x + ",x" for x in linhas[1:])]) + "\r\n"
    arq = tmp_path / "extra.csv"
    arq.write_bytes(extra.encode("utf-8-sig"))
    _importar_resumo(run, deps, arq, "extra.csv")
    assert _completed(log_lines)["counters"]["import.unknown_columns"] == 1


# ---- T1-19: decisões de revisão (R15, R17 a R20) ----

_UUID = "00000000-0000-4000-8000-{:012d}"
REVISAO = (
    "company_domain_id,decisao,motivo_decisao\n"
    + "".join(f"{_UUID.format(i)},CONFIRMAR,\n" for i in range(1, 4))
).encode()


def _revisar(run: Callable[..., Any], deps: Deps, path: Path) -> ImportSummary:
    async def go() -> ImportSummary:
        with path.open("rb") as stream:
            return await run_review_import(deps, stream=stream, filename="fila.csv")

    return cast(ImportSummary, run(go()))


def test_revisao_chama_o_aplicador_uma_vez_com_todas_as_linhas(
    run: Callable[..., Any], deps: Deps, fakes: Fakes, tmp_path: Path, tmpdir_vazio: Path
) -> None:
    arq = tmp_path / "fila.csv"
    arq.write_bytes(REVISAO)
    resumo = _revisar(run, deps, arq)
    assert len(fakes.review_applier.calls) == 1
    assert [r.line for r in fakes.review_applier.calls[0]] == [2, 3, 4]
    assert (resumo.row_count, resumo.accepted_count, resumo.rejected_count) == (3, 3, 0)
    assert resumo.already_imported is False
    assert list(tmpdir_vazio.iterdir()) == []


def test_revisao_so_com_cabecalho_chama_o_aplicador_com_tupla_vazia(
    run: Callable[..., Any], deps: Deps, fakes: Fakes, tmp_path: Path, tmpdir_vazio: Path
) -> None:
    arq = tmp_path / "fila.csv"
    arq.write_bytes(b"company_domain_id,decisao,motivo_decisao\n")
    resumo = _revisar(run, deps, arq)
    assert fakes.review_applier.calls == [()]
    assert (resumo.row_count, resumo.accepted_count, resumo.rejected_count) == (0, 0, 0)


def test_revisao_com_defeito_no_meio_grava_failed_sem_chamar_o_aplicador(
    run: Callable[..., Any],
    deps: Deps,
    fakes: Fakes,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    arq = tmp_path / "fila.csv"
    arq.write_bytes(REVISAO)
    real = runner.iter_batches

    def quebra(source: Any, **kw: Any) -> Iterator[list[Any]]:
        yield from real(source, batch_size=2)
        raise ImportFileError(errors.IMPORT_CSV_PARSE_ERROR)

    monkeypatch.setattr(runner, "iter_batches", quebra)
    with pytest.raises(ImportFileError):
        _revisar(run, deps, arq)
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.FAILED
    assert (linha.row_count, linha.accepted_count, linha.rejected_count) == (3, 0, 0)
    assert linha.rejected_report == [{"line": 0, "reason": errors.IMPORT_CSV_PARSE_ERROR}]
    assert fakes.review_applier.calls == []
    assert list(tmpdir_vazio.iterdir()) == []


def test_revisao_com_bytes_invalidos_na_linha_3_grava_failed(
    run: Callable[..., Any],
    deps: Deps,
    fakes: Fakes,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    arq = tmp_path / "fila.csv"
    cab = b"company_domain_id,decisao,motivo_decisao\n"
    arq.write_bytes(cab + f"{_UUID.format(1)},CONFIRMAR,\n".encode() + b"\xff\xfe,x,y\n")
    with pytest.raises(ImportFileError):
        _revisar(run, deps, arq)
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.FAILED
    assert (linha.row_count, linha.accepted_count, linha.rejected_count) == (0, 0, 0)
    assert fakes.review_applier.calls == []


def test_revisao_apaga_o_temporario_quando_o_aplicador_levanta(
    run: Callable[..., Any],
    deps: Deps,
    fakes: Fakes,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    arq = tmp_path / "fila.csv"
    arq.write_bytes(REVISAO)
    fakes.review_applier.fail_next(RuntimeError("queda"))
    with pytest.raises(RuntimeError):
        _revisar(run, deps, arq)
    assert list(tmpdir_vazio.iterdir()) == []
    (linha,) = _linhas(run, db_session)
    assert linha.status == ImportStatus.PROCESSING


# --- achados da revisão: cancelamento (R17), nome do arquivo (R17) ---------------------------


class _FluxoLento(io.RawIOBase):
    """Fluxo que bloqueia na primeira leitura até ser liberado (sem dormir no teste)."""

    def __init__(self) -> None:
        self.entrou = threading.Event()
        self.liberar = threading.Event()
        self.lido = False

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if self.lido:
            return b""
        self.entrou.set()
        self.liberar.wait(5)
        self.lido = True
        return b"cnpj\n11222333000181\n"


def test_cancelar_durante_a_copia_nao_deixa_temporario(
    run: Callable[..., Any], deps: Deps, tmpdir_vazio: Path
) -> None:
    fluxo = _FluxoLento()

    async def go() -> None:
        tarefa = asyncio.create_task(
            runner._begin(
                deps,
                stream=fluxo,  # type: ignore[arg-type]
                filename="x.csv",
                kind=ImportKind.COMPANIES,
                opener=runner.open_companies_csv,
                reprocess=False,
            )
        )
        await asyncio.to_thread(fluxo.entrou.wait, 5)
        tarefa.cancel()
        asyncio.get_running_loop().call_later(0.1, fluxo.liberar.set)
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    run(go())
    assert list(tmpdir_vazio.iterdir()) == []


def test_cancelar_durante_a_leitura_de_lote_propaga_cancelled_error(
    run: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    entrou = threading.Event()
    liberar = threading.Event()

    def lento() -> Iterator[list[int]]:
        entrou.set()
        liberar.wait(5)
        yield [1]

    monkeypatch.setattr(runner, "iter_batches", lambda _source: lento())

    async def go() -> None:
        tarefa = asyncio.create_task(runner._read_decisions(cast(Any, object())))
        await asyncio.to_thread(entrou.wait, 5)
        tarefa.cancel()
        asyncio.get_running_loop().call_later(0.1, liberar.set)
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    run(go())


def test_process_cancelado_durante_a_leitura_propaga_cancelled_error(
    run: Callable[..., Any], deps: Deps, monkeypatch: pytest.MonkeyPatch
) -> None:
    entrou = threading.Event()
    liberar = threading.Event()

    def lento() -> Iterator[list[int]]:
        entrou.set()
        liberar.wait(5)
        yield [1]

    monkeypatch.setattr(runner, "iter_batches", lambda _source: lento())

    async def go() -> None:
        tarefa = asyncio.create_task(
            runner._process(
                deps, cast(Any, None), cast(Any, object()), lambda _d: False, runner.ImportReport()
            )
        )
        await asyncio.to_thread(entrou.wait, 5)
        tarefa.cancel()
        asyncio.get_running_loop().call_later(0.1, liberar.set)
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    run(go())


@pytest.mark.parametrize(
    ("bruto", "esperado"),
    [
        ("leads.csv", "leads.csv"),
        ("/home/fulano/leads.csv", "leads.csv"),
        ("C:\\Users\\fulano\\Desktop\\leads.csv", "leads.csv"),
        ("a/b\\c.csv", "c.csv"),
        ("le\x00ads\u202e.csv", "leads.csv"),
        ("x" * 400 + ".csv", ("x" * 400 + ".csv")[:255]),
        ("dir/", "upload.csv"),
    ],
)
def test_safe_filename_tira_diretorio_controle_e_limita(bruto: str, esperado: str) -> None:
    assert runner._safe_filename(bruto) == esperado


def test_nome_com_caminho_windows_grava_so_o_arquivo(
    run: Callable[..., Any],
    deps: Deps,
    db_session: AsyncSession,
    tmp_path: Path,
    tmpdir_vazio: Path,
) -> None:
    arq = tmp_path / "ok.csv"
    arq.write_bytes(GOOD)
    _importar_resumo(run, deps, arq, "C:\\Users\\fulano\\Desktop\\leads.csv")
    (linha,) = _linhas(run, db_session)
    assert linha.filename == "leads.csv"


def test_duplo_cancelamento_na_leitura_propaga_cancelled_error_sem_valueerror(
    run: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """N5: o segundo cancelamento não pode fazer o `finally` fechar o gerador ainda em execução."""
    entrou = threading.Event()
    liberar = threading.Event()

    def lento() -> Iterator[list[int]]:
        entrou.set()
        liberar.wait(5)
        yield [1]

    monkeypatch.setattr(runner, "iter_batches", lambda _source: lento())

    async def go() -> None:
        tarefa = asyncio.create_task(runner._read_decisions(cast(Any, object())))
        await asyncio.to_thread(entrou.wait, 5)
        tarefa.cancel()
        await asyncio.sleep(0.05)
        tarefa.cancel()
        asyncio.get_running_loop().call_later(0.1, liberar.set)
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    run(go())


def test_duplo_cancelamento_na_copia_propaga_e_apaga_o_temporario(
    run: Callable[..., Any], deps: Deps, tmpdir_vazio: Path
) -> None:
    fluxo = _FluxoLento()

    async def go() -> None:
        tarefa = asyncio.create_task(
            runner._begin(
                deps,
                stream=fluxo,  # type: ignore[arg-type]
                filename="x.csv",
                kind=ImportKind.COMPANIES,
                opener=runner.open_companies_csv,
                reprocess=False,
            )
        )
        await asyncio.to_thread(fluxo.entrou.wait, 5)
        tarefa.cancel()
        await asyncio.sleep(0.05)
        tarefa.cancel()
        asyncio.get_running_loop().call_later(0.1, fluxo.liberar.set)
        with pytest.raises(asyncio.CancelledError):
            await tarefa

    run(go())
    assert list(tmpdir_vazio.iterdir()) == []
