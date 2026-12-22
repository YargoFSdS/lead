"""Testes da infraestrutura dos cenários da T7 (funções síncronas, não BDD)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.domain.enums import JobItemStatus, JobStatus, Step
from tests.acceptance.t7 import _banco
from tests.acceptance.t7._worker import T7State, novo_worker
from tests.fixtures.cnpj import CnpjFactory
from tests.fixtures.t7 import lotes
from tests.fixtures.t7.sessions import SerialSessionFactory


def test_cria_lote_grava_1200_empresas_distintas(
    t7: T7State, fabrica: Any, cnpj_factory: CnpjFactory, clock: Any, run: Callable[..., Any]
) -> None:
    async def _go() -> list[tuple[Any, str]]:
        async with fabrica() as s:
            _, empresas = await lotes.cria_lote(s, cnpj_factory, 1200, now=clock.now())
            await s.commit()
            return empresas

    empresas = run(_go())
    assert len(empresas) == 1200
    assert len({cnpj for _, cnpj in empresas}) == 1200
    assert run(_banco.conta_empresas(fabrica)) == 1200


def test_cria_raiz_devolve_matriz_e_filiais_da_mesma_raiz(
    t7: T7State, fabrica: Any, cnpj_factory: CnpjFactory, clock: Any, run: Callable[..., Any]
) -> None:
    async def _go() -> list[tuple[Any, str]]:
        async with fabrica() as s:
            import_id, _ = await lotes.cria_lote(s, cnpj_factory, 1, now=clock.now())
            raiz = await lotes.cria_raiz(s, cnpj_factory, import_id, filiais=2, now=clock.now())
            await s.commit()
            return raiz

    raiz = run(_go())
    assert len(raiz) == 3
    assert len({cnpj[:8] for _, cnpj in raiz}) == 1
    assert sum(1 for _, cnpj in raiz if cnpj[8:12] == "0001") == 1


def test_cria_job_e_poe_itens_gravam_o_estado_pedido(
    t7: T7State, fabrica: Any, cnpj_factory: CnpjFactory, clock: Any, run: Callable[..., Any]
) -> None:
    passado = clock.now() - timedelta(seconds=60)

    async def _go() -> Any:
        async with fabrica() as s:
            import_id, empresas = await lotes.cria_lote(s, cnpj_factory, 2, now=clock.now())
            job_id = await lotes.cria_job(s, import_id, seeded=True, now=clock.now())
            await lotes.poe_itens(
                s,
                job_id,
                [cid for cid, _ in empresas],
                Step.REGISTRY,
                status=JobItemStatus.RUNNING,
                attempt_count=3,
                locked_until=passado,
                now=clock.now(),
            )
            await s.commit()
            return job_id

    job_id = run(_go())
    job = run(_banco.job(fabrica, job_id))
    assert job.status == JobStatus.RUNNING
    assert job.seeded_at is not None
    itens = run(_banco.itens(fabrica, job_id))
    assert len(itens) == 2
    for item in itens:
        assert item.status == JobItemStatus.RUNNING
        assert item.attempt_count == 3
        assert item.locked_until == passado
    contagem = run(_banco.contagem_por_status(fabrica, job_id))
    assert contagem == {JobItemStatus.RUNNING: 2}


@pytest.mark.lento
def test_fabrica_lento_devolve_a_fabrica_com_commit(
    fabrica: Any, committed_session_factory: async_sessionmaker[Any]
) -> None:
    assert fabrica is committed_session_factory


def test_fabrica_comum_devolve_a_serial(fabrica: Any) -> None:
    assert isinstance(fabrica, SerialSessionFactory)


def test_novo_worker_ainda_nao_implementado(t7: T7State, run: Callable[..., Any]) -> None:
    with pytest.raises(NotImplementedError, match=r"T7: Worker\.start"):
        novo_worker(run, t7)
