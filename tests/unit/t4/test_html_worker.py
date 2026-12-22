"""R29: o trabalho sobre HTML roda num processo filho com prazo e limite de memória."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

from app.domain.enums import PageKind
from app.providers.http import html_worker
from app.providers.http.needs_js import page_needs_js
from app.services.contact_extraction import ExtractionResult, extract_contacts
from app.services.contact_extraction.extractor import skipped_result


@pytest.fixture(autouse=True)
def processo_real() -> Iterator[None]:
    """Sobrepõe a fixture de linha do conftest: aqui o pool é de verdade."""
    html_worker.use_inline(False)
    yield
    html_worker._discard_pool()


def _pid() -> int:
    return os.getpid()


def _dorme(segundos: float) -> str:
    time.sleep(segundos)
    return "terminou"


def _aloca(bytes_: int) -> int:
    return len(bytearray(bytes_))


def _morre() -> None:
    os._exit(1)


def _ola() -> str:
    return "ola"


async def test_executa_em_outro_processo() -> None:
    pid = await html_worker.run_isolated(_pid, default=-1)

    assert pid not in (-1, os.getpid())


async def test_extracao_real_volta_do_filho_com_contatos() -> None:
    resultado = await html_worker.run_isolated(
        extract_contacts,
        "<body><p>Comercial: vendas@empresa.com.br</p></body>",
        default=skipped_result(),
        page_url="https://empresa.com.br/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.com.br",
        captured_at=datetime(2026, 12, 22, tzinfo=UTC),
    )

    assert isinstance(resultado, ExtractionResult)
    assert [c.contact.normalized_value for c in resultado.contacts] == ["vendas@empresa.com.br"]


async def test_page_needs_js_no_filho() -> None:
    html = "<body><div id=root></div><script></script></body>"

    assert await html_worker.run_isolated(page_needs_js, html, default=False) is True


async def test_estouro_de_tempo_devolve_default_e_nao_trava() -> None:
    inicio = time.perf_counter()
    valor = await html_worker.run_isolated(_dorme, 60.0, default="pulou", limit_seconds=1.5)

    assert valor == "pulou"
    assert time.perf_counter() - inicio < 10.0
    # o pool foi reciclado: a próxima chamada funciona
    assert await html_worker.run_isolated(_ola, default="x", limit_seconds=15.0) == "ola"


async def test_estouro_de_memoria_devolve_default() -> None:
    valor = await html_worker.run_isolated(_aloca, 4 << 30, default=-1)

    assert valor == -1
    assert await html_worker.run_isolated(_ola, default="x", limit_seconds=15.0) == "ola"


async def test_worker_que_morre_devolve_default_sem_travar() -> None:
    inicio = time.perf_counter()
    valor = await html_worker.run_isolated(_morre, default="pulou")

    assert valor == "pulou"
    assert time.perf_counter() - inicio < 15.0
    assert await html_worker.run_isolated(_ola, default="x", limit_seconds=15.0) == "ola"


async def test_chamada_que_estoura_nao_derruba_a_vizinha() -> None:
    lenta, rapida = await asyncio.gather(
        html_worker.run_isolated(_dorme, 60.0, default="pulou", limit_seconds=2.0),
        html_worker.run_isolated(_ola, default="x", limit_seconds=20.0),
    )

    assert lenta == "pulou"
    assert rapida == "ola"


async def test_modo_em_linha_executa_no_mesmo_processo() -> None:
    html_worker.use_inline(True)

    assert await html_worker.run_isolated(_pid, default=-1) == os.getpid()


def _aquece() -> list[object]:
    return [html_worker.run_isolated(_ola, default="x", limit_seconds=30.0) for _ in range(2)]


async def test_tempo_de_fila_nao_conta_no_prazo() -> None:
    """6 chamadas de 0,5 s, prazo de 1 s, 2 slots: a fila passa de 1 s e nenhuma cai."""
    await asyncio.gather(*_aquece())  # type: ignore[arg-type]
    inicio = time.perf_counter()
    resultados = await asyncio.gather(
        *[
            html_worker.run_isolated(_dorme, 0.5, default="perdida", limit_seconds=1.0)
            for _ in range(6)
        ]
    )

    assert resultados == ["terminou"] * 6
    assert time.perf_counter() - inicio > 1.2  # houve fila de verdade


async def test_hostis_nao_cancelam_as_honestas_da_fila() -> None:
    hostis = [
        html_worker.run_isolated(_dorme, 60.0, default="pulou", limit_seconds=1.5) for _ in range(2)
    ]
    honestas = [
        html_worker.run_isolated(_dorme, 0.1, default="perdida", limit_seconds=20.0)
        for _ in range(2)
    ]
    resultados = await asyncio.gather(*hostis, *honestas, return_exceptions=True)

    assert resultados == ["pulou", "pulou", "terminou", "terminou"]


async def test_vizinha_em_voo_no_instante_do_kill_termina() -> None:
    async def vizinha() -> str:
        await asyncio.sleep(0.5)  # entra no outro slot, já com o hostil em curso
        return await html_worker.run_isolated(_dorme, 2.5, default="perdida", limit_seconds=20.0)

    hostil, honesta = await asyncio.gather(
        html_worker.run_isolated(_dorme, 60.0, default="pulou", limit_seconds=2.0), vizinha()
    )

    assert (hostil, honesta) == ("pulou", "terminou")


def _filhos() -> list[Any]:
    pool = html_worker._get_pool()
    return [p for s in pool.slots if s.executor for p in s.executor._processes.values()]


async def test_cancelamento_mata_o_filho_da_chamada() -> None:
    tarefa = asyncio.create_task(html_worker.run_isolated(_dorme, 600.0, default="x"))
    await asyncio.sleep(1.5)
    filhos = _filhos()
    assert filhos
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarefa
    for filho in filhos:
        filho.join(5.0)
        assert not filho.is_alive()


async def test_shutdown_pool_mata_todos_os_filhos() -> None:
    await asyncio.gather(*_aquece())  # type: ignore[arg-type]
    filhos = _filhos()
    assert filhos

    html_worker.shutdown_pool()

    for filho in filhos:
        filho.join(5.0)
        assert not filho.is_alive()


def test_limite_de_memoria_e_512_mib() -> None:
    assert html_worker.MEMORY_LIMIT_BYTES == 512 * 1024 * 1024


async def test_pagina_de_2600_filiais_cabe_no_limite_de_512_mib() -> None:
    linhas = "".join(
        f"<tr><td>Filial {i}</td><td><a href='mailto:f{i}@empresa.com.br'>f{i}@empresa.com.br</a>"
        f"</td><td>(11) 3{i:03d}-0000</td><td><span class=x><i class=icon></i></span></td></tr>"
        for i in range(2600)
    )
    resultado = await html_worker.run_isolated(
        extract_contacts,
        f"<html><body><table>{linhas}</table></body></html>",
        default=skipped_result(),
        page_url="https://empresa.com.br/",
        page_kind=PageKind.HOME,
        site_fqdn="empresa.com.br",
        captured_at=datetime(2026, 12, 22, tzinfo=UTC),
        limit_seconds=30.0,
    )

    assert resultado.counters["skipped_oversized"] == 0
    assert len(resultado.contacts) > 0
