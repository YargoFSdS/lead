"""Semeadura paginada `seed_next_page` (T7-20; spec 07 R3, R23 b)."""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.deps import Deps
from app.domain.enums import JobStatus, Step
from app.repositories.models import CompanyRow, JobItemRow, JobRow
from app.worker import seeding
from tests.conftest import TEST_NOW
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7.lotes import cria_job, cria_lote, cria_raiz

COUNTER = "worker.companies_seeded"
P = JobStatus.PAUSED_BUDGET


def db_test(fn: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    """Roda o teste async no laço da fixture `run` (a mesma da conexão de `db_session`)."""
    sig = inspect.signature(fn)
    extra = inspect.Parameter("run", inspect.Parameter.KEYWORD_ONLY)

    def wrapper(*args: Any, run: Callable[[Awaitable[None]], None], **kwargs: Any) -> None:
        run(fn(*args, **kwargs))

    wrapper.__signature__ = sig.replace(parameters=[*sig.parameters.values(), extra])  # type: ignore[attr-defined]
    wrapper.__name__ = fn.__name__
    wrapper.__doc__ = fn.__doc__
    return wrapper


async def _job(db: AsyncSession, id_: UUID) -> JobRow:
    row = await db.scalar(
        select(JobRow).where(JobRow.id == id_).execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def _cnpjs_na_ordem(db: AsyncSession, job_id: UUID) -> list[str]:
    """CNPJs dos itens REGISTRY do job, na ordem de criação (`seq`)."""
    rows = await db.scalars(
        select(CompanyRow.cnpj)
        .join(JobItemRow, JobItemRow.company_id == CompanyRow.id)
        .where(JobItemRow.job_id == job_id, JobItemRow.step == Step.REGISTRY)
        .order_by(JobItemRow.seq)
    )
    return list(rows)


async def _semeia_tudo(deps: Deps, db: AsyncSession, job_id: UUID, limite: int) -> list[bool]:
    """Chama `seed_next_page` com o job relido a cada página, até `limite` chamadas."""
    devolvidos: list[bool] = []
    for _ in range(limite):
        devolvidos.append(await seeding.seed_next_page(deps, await _job(db, job_id)))
        if devolvidos[-1]:
            break
    return devolvidos


# ---------- paginação ----------


@db_test
async def test_lote_de_1200_empresas_e_semeado_em_tres_paginas(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1200, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, now=TEST_NOW)
    ordem_final: list[str] = []

    devolvidos: list[bool] = []
    contadores: list[int] = []
    cursores: list[str | None] = []
    seeded: list[object] = []
    for _ in range(3):
        devolvidos.append(await seeding.seed_next_page(deps, await _job(db_session, job_id)))
        job = await _job(db_session, job_id)
        contadores.append(job.counters[COUNTER])
        cursores.append(job.seed_cursor)
        seeded.append(job.seeded_at)
        ordem_final = await _cnpjs_na_ordem(db_session, job_id)

    assert devolvidos == [False, False, True]
    assert contadores == [500, 1000, 1200]
    # o cursor é o CNPJ da última empresa da página, na ordem de criação dos itens
    assert cursores[0] == ordem_final[499]
    assert cursores[1] == ordem_final[999]
    assert cursores[2] == ordem_final[1199]
    # seeded_at só preenchido na terceira página
    assert seeded[0] is None
    assert seeded[1] is None
    assert seeded[2] == TEST_NOW
    assert len(ordem_final) == 1200
    assert len(set(ordem_final)) == 1200


@db_test
async def test_max_companies_10_semeia_uma_pagina_terminada(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 50, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, max_companies=10, now=TEST_NOW)

    assert await seeding.seed_next_page(deps, await _job(db_session, job_id)) is True

    job = await _job(db_session, job_id)
    ordem = await _cnpjs_na_ordem(db_session, job_id)
    assert len(ordem) == 10
    assert job.counters[COUNTER] == 10
    assert job.seed_cursor == ordem[-1]
    assert job.seeded_at == TEST_NOW


@db_test
async def test_max_companies_600_semeia_500_e_100(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1200, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, max_companies=600, now=TEST_NOW)

    primeira = await seeding.seed_next_page(deps, await _job(db_session, job_id))
    assert primeira is False
    assert (await _job(db_session, job_id)).counters[COUNTER] == 500

    segunda = await seeding.seed_next_page(deps, await _job(db_session, job_id))
    assert segunda is True
    job = await _job(db_session, job_id)
    assert job.counters[COUNTER] == 600
    assert len(await _cnpjs_na_ordem(db_session, job_id)) == 600


@db_test
async def test_retomada_comeca_no_501_sem_duplicar(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 1200, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, now=TEST_NOW)
    assert await seeding.seed_next_page(deps, await _job(db_session, job_id)) is False
    primeira_parte = await _cnpjs_na_ordem(db_session, job_id)
    assert (await _job(db_session, job_id)).seed_cursor == primeira_parte[499]

    # uma nova leitura do job (como após uma queda) continua do cursor gravado
    devolvidos = await _semeia_tudo(deps, db_session, job_id, limite=5)

    assert devolvidos == [False, True]
    ordem = await _cnpjs_na_ordem(db_session, job_id)
    assert ordem[:500] == primeira_parte
    assert len(ordem) == 1200
    assert len(set(ordem)) == 1200
    assert (await _job(db_session, job_id)).counters[COUNTER] == 1200


@db_test
async def test_ordem_matriz_primeiro_e_filiais_por_raiz(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 0, now=TEST_NOW)
    # gravadas fora de ordem: raiz B antes da raiz A
    raiz_b = await cria_raiz(
        db_session, cnpj_factory, import_id, filiais=2, com_matriz=False, now=TEST_NOW
    )
    raiz_a = await cria_raiz(
        db_session, cnpj_factory, import_id, filiais=2, com_matriz=True, now=TEST_NOW
    )
    matriz_a, *filiais_a = (cnpj for _, cnpj in raiz_a)
    filiais_b = [cnpj for _, cnpj in raiz_b]
    job_id = await cria_job(db_session, import_id, now=TEST_NOW)

    assert await seeding.seed_next_page(deps, await _job(db_session, job_id)) is True

    ordem = await _cnpjs_na_ordem(db_session, job_id)
    raiz_de_a, raiz_de_b = matriz_a[:8], filiais_b[0][:8]
    esperado_por_raiz = {
        raiz_de_a: [matriz_a, *sorted(filiais_a)],
        raiz_de_b: sorted(filiais_b),
    }
    esperado = [c for raiz in sorted(esperado_por_raiz) for c in esperado_por_raiz[raiz]]
    assert ordem == esperado


@db_test
async def test_lote_vazio_termina_na_primeira_pagina(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 0, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, now=TEST_NOW)

    assert await seeding.seed_next_page(deps, await _job(db_session, job_id)) is True

    job = await _job(db_session, job_id)
    assert job.seeded_at == TEST_NOW
    assert COUNTER not in job.counters
    assert await _cnpjs_na_ordem(db_session, job_id) == []


@db_test
async def test_job_pausado_sem_seeded_at_semeia_ate_o_fim(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 12, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, status=P, now=TEST_NOW)

    devolvidos = await _semeia_tudo(deps, db_session, job_id, limite=3)

    assert devolvidos == [True]
    job = await _job(db_session, job_id)
    assert job.status is P
    assert job.seeded_at == TEST_NOW
    assert job.counters[COUNTER] == 12


@db_test
async def test_pagina_gera_log_com_criados_e_fim(
    deps: Deps,
    db_session: AsyncSession,
    cnpj_factory: CnpjFactory,
    log_lines: list[str],
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 3, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, now=TEST_NOW)

    await seeding.seed_next_page(deps, await _job(db_session, job_id))

    eventos = [json.loads(line) for line in log_lines]
    semeados = [e for e in eventos if e["event"] == "worker.job.seeded"]
    assert len(semeados) == 1
    assert semeados[0]["job_id"] == str(job_id)
    assert semeados[0]["items_created"] == 3
    assert semeados[0]["done"] is True


@db_test
async def test_job_ja_semeado_nao_cria_itens_e_devolve_true(
    deps: Deps, db_session: AsyncSession, cnpj_factory: CnpjFactory
) -> None:
    import_id, _ = await cria_lote(db_session, cnpj_factory, 3, now=TEST_NOW)
    job_id = await cria_job(db_session, import_id, seeded=True, now=TEST_NOW)

    assert await seeding.seed_next_page(deps, await _job(db_session, job_id)) is True

    assert await _cnpjs_na_ordem(db_session, job_id) == []
    assert COUNTER not in (await _job(db_session, job_id)).counters


async def _semeia_em_paralelo(deps: Deps, job: JobRow) -> list[bool]:
    return list(
        await asyncio.gather(
            seeding.seed_next_page(deps, job),
            seeding.seed_next_page(deps, job),
        )
    )


@db_test
async def test_duas_chamadas_simultaneas_com_o_mesmo_job_nao_duplicam(
    deps: Deps,
    committed_session_factory: Any,
    cnpj_factory: CnpjFactory,
) -> None:
    async with committed_session_factory() as s:
        import_id, _ = await cria_lote(s, cnpj_factory, 3, now=TEST_NOW)
        job_id = await cria_job(s, import_id, now=TEST_NOW)
        await s.commit()
    real = dataclasses.replace(deps, session_factory=committed_session_factory)
    async with committed_session_factory() as s:
        job = await _job(s, job_id)

    await _semeia_em_paralelo(real, job)

    async with committed_session_factory() as s:
        assert len(await _cnpjs_na_ordem(s, job_id)) == 3
        assert (await _job(s, job_id)).counters[COUNTER] == 3


def test_seed_next_page_tem_assinatura_publica() -> None:
    assert inspect.iscoroutinefunction(seeding.seed_next_page)
    assert list(inspect.signature(seeding.seed_next_page).parameters) == ["deps", "job"]
