"""Testes com banco da carga da lista (spec 02 Parte I, I.8 último parágrafo, I.10 e I.13; T2-11).

Cobrem R10 (snapshot e idempotência), R14 e R16 (logs e erros), R18 a R20 (lote, cruzamento e
registro) e R21 (a carga não toca as outras tabelas). Funções síncronas: código assíncrono passa
pela fixture `run`. Pastas em `tmp_path`, geradas com `tests/fixtures/t2/radarlead/builders.py`.
Provedores são só os fakes de `fakes`; nenhum chamado (R13).
"""

from __future__ import annotations

import dataclasses
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.normalize import format_cnpj
from app.domain.deps import Deps
from app.domain.enums import (
    ContactOrigin,
    ContactType,
    EmailDomainKind,
    ImportKind,
    RegistryStatus,
    SharedReason,
    Step,
)
from app.domain.models import JobOptions, RegistryLoadSummary
from app.repositories import companies as companies_repo
from app.repositories import contacts as contacts_repo
from app.repositories import domains as domains_repo
from app.repositories import imports as imports_repo
from app.repositories import job_items as items_repo
from app.repositories import jobs as jobs_repo
from app.repositories import registry as registry_repo
from app.repositories.models import Base, RegistryRecordRow
from app.repositories.types import (
    CompanyUpsert,
    ContactUpsert,
    JobCreate,
    RegistryRecordUpsert,
)
from app.services.registry import loader
from app.services.registry.errors import RegistryLoadError
from tests.conftest import TEST_NOW, Fakes
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t2.radarlead.builders import write_radarlead_csv

PEPPER = b"pepper-de-teste"
SC = Path(__file__).resolve().parents[2] / "fixtures" / "t2" / "radarlead" / "SC"
NOVE_CNPJS = (
    "11222333000181",
    "11222333000262",
    "22333444000181",
    "33444555000181",
    "44555666000181",
    "55666777000181",
    "66777888000181",
    "77888999000181",
    "12ABC34501DE35",
)
TABELAS_R21 = (
    "companies",
    "contacts",
    "contact_checks",
    "domains",
    "company_domains",
    "evidence",
    "company_domain_evidence",
    "suppression_list",
    "jobs",
    "job_items",
    "provider_usage",
)
MOMENTO_CARGA = datetime(2026, 12, 21, 15, 0, 0, tzinfo=UTC)


# --- Helpers ---------------------------------------------------------------------------------


def _deps_em(deps: Deps, momento: datetime) -> Deps:
    """Os mesmos `deps` com o relógio fixado em `momento` (o `loaded_at` vem dele)."""
    return dataclasses.replace(deps, clock=FrozenClock(momento))


def _carga(
    run: Callable[..., Any],
    deps: Deps,
    pasta: Path,
    snapshot: str,
    **kwargs: Any,
) -> RegistryLoadSummary:
    return run(loader.run_load(deps, directory=pasta, snapshot=snapshot, **kwargs))


def _eventos(log_lines: list[str], nome: str) -> list[dict[str, Any]]:
    eventos = [json.loads(linha) for linha in log_lines]
    return [e for e in eventos if e.get("event") == nome]


def _evento_unico(log_lines: list[str], nome: str) -> dict[str, Any]:
    achados = _eventos(log_lines, nome)
    assert len(achados) == 1, f"esperava um {nome}, achei {len(achados)}"
    return achados[0]


def _import_id(db_session: AsyncSession, run: Callable[..., Any]) -> uuid.UUID:
    import_id, _ = run(
        imports_repo.create_import(
            db_session,
            kind=ImportKind.COMPANIES,
            filename="loader_extra.csv",
            sha256=uuid.uuid4().hex * 2,
            now=TEST_NOW,
        )
    )
    return import_id


def _empresa(
    db_session: AsyncSession, run: Callable[..., Any], import_id: uuid.UUID, cnpj: str
) -> uuid.UUID:
    company_id, _ = run(
        companies_repo.upsert_company(
            db_session,
            CompanyUpsert(cnpj=cnpj, import_id=import_id, legal_name="Exemplo Ltda"),
            now=TEST_NOW,
        )
    )
    return company_id


def _semeia_registro(
    db_session: AsyncSession,
    run: Callable[..., Any],
    cnpj: str,
    snapshot: str,
    dominio: str,
) -> None:
    run(
        registry_repo.bulk_upsert_registry_records(
            db_session,
            [
                RegistryRecordUpsert(
                    cnpj=cnpj,
                    status=RegistryStatus.ACTIVE,
                    status_date=None,
                    is_head=False,
                    legal_nature_code=None,
                    cnae_main=None,
                    email_domain=dominio,
                    email_domain_kind=EmailDomainKind.CORPORATE,
                    snapshot=snapshot,
                )
            ],
            now=TEST_NOW,
        )
    )


def _registro(db_session: AsyncSession, run: Callable[..., Any], cnpj: str) -> RegistryRecordRow:
    row = run(registry_repo.get_registry_record(db_session, cnpj))
    assert row is not None, "o registro deveria existir"
    return row


def _contagens(db_session: AsyncSession, run: Callable[..., Any]) -> dict[str, int]:
    return {
        nome: run(db_session.scalar(select(func.count()).select_from(Base.metadata.tables[nome])))
        for nome in TABELAS_R21
    }


def _fakes_sem_chamadas(fakes: Fakes) -> None:
    """Todo fake de `fakes` sem chamada registrada e sem cobrança (R13)."""
    for campo in dataclasses.fields(fakes):
        objeto = getattr(fakes, campo.name)
        for atributo in ("calls", "host_calls", "mx_calls", "charges"):
            if hasattr(objeto, atributo):
                assert list(getattr(objeto, atributo)) == [], f"{campo.name}.{atributo}"


def _espiao_lotes(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Tamanho de cada chamada a `bulk_upsert_registry_records` (o loader usa o módulo do repo)."""
    tamanhos: list[int] = []
    original = registry_repo.bulk_upsert_registry_records

    async def espia(session: AsyncSession, rows: Any, *, now: datetime) -> int:
        tamanhos.append(len(rows))
        return await original(session, rows, now=now)

    monkeypatch.setattr(registry_repo, "bulk_upsert_registry_records", espia)
    return tamanhos


def _lead(cnpj: str, email: str = "") -> dict[str, str]:
    return {"CNPJ": cnpj, "E-mail": email}


# --- R10: snapshot e idempotência ------------------------------------------------------------


def test_r10_sem_registro_insere_com_o_now_da_carga(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "lista.csv", [_lead(cnpj, "contato@empresa.example")])

    _carga(run, _deps_em(deps, MOMENTO_CARGA), pasta, "2026-12")

    row = _registro(db_session, run, cnpj)
    assert row.snapshot == "2026-12"
    assert row.email_domain == "empresa.example"
    assert row.loaded_at == MOMENTO_CARGA


def test_r10_snapshot_mais_antigo_e_substituido(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    _semeia_registro(db_session, run, cnpj, "2026-11", "antigo.example")
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "lista.csv", [_lead(cnpj, "contato@novo.example")])

    _carga(run, _deps_em(deps, MOMENTO_CARGA), pasta, "2026-12")

    row = _registro(db_session, run, cnpj)
    assert row.snapshot == "2026-12"
    assert row.email_domain == "novo.example"
    assert row.loaded_at == MOMENTO_CARGA


def test_r10_snapshot_mais_novo_nao_e_alterado(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    _semeia_registro(db_session, run, cnpj, "2027-01", "antigo.example")
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "lista.csv", [_lead(cnpj, "contato@novo.example")])

    _carga(run, _deps_em(deps, MOMENTO_CARGA), pasta, "2026-12")

    row = _registro(db_session, run, cnpj)
    assert row.snapshot == "2027-01"
    assert row.email_domain == "antigo.example"
    assert row.loaded_at == TEST_NOW
    completed = _evento_unico(log_lines, "registry.load.completed")
    assert completed["skipped_older_snapshot"] == 1
    assert completed["upserted"] == 0


def test_r10_recarregar_o_mesmo_snapshot_mantem_os_valores(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "lista.csv", [_lead(cnpj, "contato@empresa.example")])

    _carga(run, _deps_em(deps, MOMENTO_CARGA), pasta, "2026-12")
    primeira = _registro(db_session, run, cnpj)
    valores_1 = (
        primeira.status,
        primeira.status_date,
        primeira.is_head,
        primeira.legal_nature_code,
        primeira.cnae_main,
        primeira.email_domain,
        primeira.email_domain_kind,
        primeira.snapshot,
    )
    depois = datetime(2026, 12, 21, 18, 0, 0, tzinfo=UTC)

    _carga(run, _deps_em(deps, depois), pasta, "2026-12")

    segunda = _registro(db_session, run, cnpj)
    valores_2 = (
        segunda.status,
        segunda.status_date,
        segunda.is_head,
        segunda.legal_nature_code,
        segunda.cnae_main,
        segunda.email_domain,
        segunda.email_domain_kind,
        segunda.snapshot,
    )
    assert valores_1 == valores_2
    assert segunda.loaded_at == depois


# --- R20 e R19: lote de gravação, primeira ocorrência e cruzamento ----------------------------


def test_lotes_de_gravacao_tem_no_maximo_1000_linhas(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import_id = _import_id(db_session, run)
    cnpjs: list[str] = []
    while len(cnpjs) < 2500:
        candidato = cnpj_factory.numeric()
        if candidato not in cnpjs:
            cnpjs.append(candidato)
    for inicio in range(0, 2500, 1000):
        lote = [
            CompanyUpsert(cnpj=c, import_id=import_id, legal_name="Exemplo Ltda")
            for c in cnpjs[inicio : inicio + 1000]
        ]
        run(companies_repo.bulk_upsert_companies(db_session, lote, now=TEST_NOW))
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "lista.csv", [_lead(c) for c in cnpjs])
    tamanhos = _espiao_lotes(monkeypatch)

    resumo = _carga(run, deps, pasta, "2026-12")

    assert tamanhos == [1000, 1000, 500]
    assert resumo.rows_matched == 2500


def test_cnpj_repetido_no_mesmo_arquivo_fica_com_a_primeira_linha(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(
        pasta / "lista.csv",
        [
            _lead(cnpj, "primeiro@primeiro.example"),
            _lead(cnpj, "segundo@segundo.example"),
        ],
    )

    resumo = _carga(run, deps, pasta, "2026-12")

    assert resumo.rows_scanned == 2
    assert resumo.rows_matched == 1
    assert _registro(db_session, run, cnpj).email_domain == "primeiro.example"


def test_provedor_gratuito_padrao_sem_is_free_domain(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "lista.csv", [_lead(cnpj, "exemplo@gmail.com")])

    _carga(run, deps, pasta, "2026-12")

    assert _registro(db_session, run, cnpj).email_domain_kind is EmailDomainKind.FREE_PROVIDER


def test_pasta_sc_resumo_log_e_registros(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    fakes: Fakes,
    log_lines: list[str],
) -> None:
    import_id = _import_id(db_session, run)
    for cnpj in NOVE_CNPJS:
        _empresa(db_session, run, import_id, cnpj)

    resumo = _carga(
        run,
        deps,
        SC,
        "2026-12",
        is_free_domain=lambda dominio: dominio == "webmail-gratis.example",
    )

    assert resumo == RegistryLoadSummary(
        snapshot="2026-12", files_read=1, rows_scanned=10, rows_matched=9
    )
    completed = _evento_unico(log_lines, "registry.load.completed")
    assert completed["list_files"] == 1
    assert completed["files_ignored"] == 0
    assert completed["rows_malformed"] == 1
    assert completed["imported_without_record"] == 0
    assert completed["upserted"] == 9
    assert completed["email_domain_invalid"] == 1
    assert completed["domains_free"] == 1
    assert completed["domains_corporate"] == 5
    assert completed["domains_shared"] == 0
    registros = run(db_session.scalars(select(RegistryRecordRow)))
    linhas = list(registros.all())
    assert len(linhas) == 9
    for linha in linhas:
        for coluna in RegistryRecordRow.__table__.columns:
            assert "NAO-LER" not in str(getattr(linha, coluna.key))
    assert not any("NAO-LER" in linha for linha in log_lines)
    _fakes_sem_chamadas(fakes)


# --- R21: a carga não toca as outras tabelas -------------------------------------------------


def _semeia_base_com_job(db_session: AsyncSession, run: Callable[..., Any], cnpj: str) -> None:
    import_id = _import_id(db_session, run)
    empresa_id = _empresa(db_session, run, import_id, cnpj)
    run(
        contacts_repo.upsert_contact(
            db_session,
            ContactUpsert(
                type=ContactType.EMAIL,
                normalized_value="contato@empresa.example",
                origin=ContactOrigin.IMPORT,
                company_id=empresa_id,
            ),
            pepper=PEPPER,
            now=TEST_NOW,
        )
    )
    dominio = run(domains_repo.get_or_create_domain(db_session, "compartilhado.example"))
    run(domains_repo.mark_shared(db_session, dominio.id, SharedReason.MANUAL, now=TEST_NOW))
    job_id, _ = run(
        jobs_repo.create_job(
            db_session,
            JobCreate(import_id=import_id, options=JobOptions(), budget_usd=Decimal("10")),
            now=TEST_NOW,
        )
    )
    run(items_repo.enqueue_items(db_session, job_id, [empresa_id], Step.REGISTRY, now=TEST_NOW))


def test_r21_carga_nao_altera_as_outras_tabelas(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
) -> None:
    cnpj = cnpj_factory.numeric()
    _semeia_base_com_job(db_session, run, cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "lista.csv", [_lead(cnpj, "contato@empresa.example")])
    antes = _contagens(db_session, run)

    _carga(run, deps, pasta, "2026-12")

    assert _contagens(db_session, run) == antes
    assert _registro(db_session, run, cnpj).email_domain == "empresa.example"


def test_r21_carga_que_falha_tambem_nao_altera_as_outras_tabelas(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
) -> None:
    cnpj = cnpj_factory.numeric()
    _semeia_base_com_job(db_session, run, cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "a.csv", [_lead(cnpj, "contato@empresa.example")])
    _quebra_arquivo(pasta / "b.csv")
    antes = _contagens(db_session, run)

    with pytest.raises(RegistryLoadError):
        _carga(run, deps, pasta, "2026-12")

    assert _contagens(db_session, run) == antes


def _quebra_arquivo(path: Path) -> None:
    """Arquivo com cabeçalho válido e uma linha com bytes que não são UTF-8 (R15)."""
    cabecalho = "id,UF,Município,Estado,Via/Origem,E-mail,CNPJ\r\n".encode()
    path.write_bytes(cabecalho + b"x,y,z,confirmado,principal,a@b.example,\r\n" + b"\xff\xfe\r\n")


# --- R10 e I.10: snapshot inválido não toca o disco -------------------------------------------


@pytest.mark.parametrize("snapshot", ["2026", "dez-2026", "2026-13", "2026-00"])
def test_snapshot_invalido_nao_toca_o_disco(
    deps: Deps,
    run: Callable[..., Any],
    snapshot: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chamadas: list[Path] = []

    def espia_pasta(directory: Path) -> None:
        chamadas.append(directory)

    monkeypatch.setattr(loader, "find_list_files", espia_pasta)

    with pytest.raises(RegistryLoadError) as erro:
        run(loader.load_registry(deps, directory=Path("/nao/existe"), snapshot=snapshot))

    assert erro.value.code == "REGISTRY_SNAPSHOT_INVALID"
    assert chamadas == []


# --- R15 e I.10: leitura quebrada e privacidade do log ----------------------------------------


def test_erro_de_leitura_no_segundo_arquivo_registra_falha_sem_o_conteudo(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "a.csv", [_lead(cnpj, "contato@empresa.example")])
    cabecalho = "id,UF,Município,Estado,Via/Origem,E-mail,CNPJ\r\n".encode()
    (pasta / "b.csv").write_bytes(
        cabecalho + b"x,y,z,confirmado,principal,a@b.example,\r\n" + b"\xff\xfe MARCADOR-LINHA\r\n"
    )

    with pytest.raises(RegistryLoadError) as erro:
        _carga(run, deps, pasta, "2026-12")

    assert erro.value.code == "REGISTRY_READ_ERROR"
    falha = _evento_unico(log_lines, "registry.load.failed")
    assert falha["error_code"] == "REGISTRY_READ_ERROR"
    assert not any("MARCADOR-LINHA" in linha for linha in log_lines)


def test_log_da_carga_nao_tem_cnpj_email_dominio_nem_caminho(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(
        pasta / "lista.csv",
        [
            _lead(cnpj, "pessoa@privado-empresa.example"),
            _lead("99999999999999", "outra@privado-empresa.example"),
        ],
    )

    _carga(run, deps, pasta, "2026-12")

    proibidos = (
        cnpj,
        format_cnpj(cnpj),
        "pessoa@privado-empresa.example",
        "privado-empresa.example",
        str(tmp_path),
    )
    assert log_lines, "a carga deveria ter logado"
    for linha in log_lines:
        for texto in proibidos:
            assert texto not in linha, f"o log contém {texto[:4]}..."


# --- R13: nenhum provedor e nenhuma cobrança -------------------------------------------------


def test_carga_nao_chama_provedores_nem_cobra(
    db_session: AsyncSession,
    run: Callable[..., Any],
    deps: Deps,
    fakes: Fakes,
    tmp_path: Path,
    cnpj_factory: CnpjFactory,
) -> None:
    cnpj = cnpj_factory.numeric()
    _empresa(db_session, run, _import_id(db_session, run), cnpj)
    pasta = tmp_path / "lista"
    pasta.mkdir()
    write_radarlead_csv(pasta / "lista.csv", [_lead(cnpj, "contato@empresa.example")])

    _carga(run, deps, pasta, "2026-12")

    _fakes_sem_chamadas(fakes)
