"""R29: o trabalho sobre HTML roda num processo filho com prazo e limite de memória."""

from __future__ import annotations

import asyncio
import os
import resource
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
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


def _morreu(filho: Any) -> bool:
    """Morto ou zumbi. `is_alive()` pode mentir quando o gerenciador do executor reapa o filho
    ao mesmo tempo (a corrida do `waitpid` devolve "vivo" para sempre), então confere o /proc."""
    filho.join(5.0)
    if not filho.is_alive():
        return True
    try:
        estado = Path(f"/proc/{filho.pid}/stat").read_text().rpartition(")")[2].split()[0]
    except FileNotFoundError:
        return True
    return estado in ("Z", "X")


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
        assert _morreu(filho)


async def test_shutdown_pool_mata_todos_os_filhos() -> None:
    await asyncio.gather(*_aquece())  # type: ignore[arg-type]
    filhos = _filhos()
    assert filhos

    html_worker.shutdown_pool()

    for filho in filhos:
        assert _morreu(filho)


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


# --- quarta rodada: disjuntor e orçamento por domínio (M3), limite de CPU (B1) ----------------


def _limite_cpu() -> int:
    return resource.getrlimit(resource.RLIMIT_CPU)[0]


def _cpu_usada() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime


def test_orcamento_por_dominio_e_de_20_segundos() -> None:
    assert html_worker.DOMAIN_BUDGET_SECONDS == 20.0
    assert html_worker.CPU_LIMIT_SECONDS == 30


async def test_filho_tem_limite_de_cpu_de_30_segundos_por_chamada() -> None:
    limite = await html_worker.run_isolated(_limite_cpu, default=-1)
    usada = await html_worker.run_isolated(_cpu_usada, default=-1.0)

    assert limite != resource.RLIM_INFINITY
    assert limite > 0
    assert limite <= usada + html_worker.CPU_LIMIT_SECONDS + 1  # relativo ao que já gastou


async def test_disjuntor_apos_estouro_as_demais_chamadas_do_dominio_pulam() -> None:
    await asyncio.gather(*_aquece())  # type: ignore[arg-type]
    with html_worker.isolation_budget() as budget:
        assert await html_worker.run_isolated(_dorme, 60.0, default="pulou", limit_seconds=1.0) == (
            "pulou"
        )
        assert budget.tripped
        inicio = time.perf_counter()
        # chamada que daria certo: o disjuntor a pula sem tocar no pool
        assert await html_worker.run_isolated(_ola, default="pulou") == "pulou"
        assert time.perf_counter() - inicio < 0.2
    # fora do escopo (outro domínio) segue normal
    assert await html_worker.run_isolated(_ola, default="x", limit_seconds=15.0) == "ola"


async def test_orcamento_acumulado_de_tempo_isolado_por_dominio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await asyncio.gather(*_aquece())  # type: ignore[arg-type]
    monkeypatch.setattr(html_worker, "DOMAIN_BUDGET_SECONDS", 0.5)
    with html_worker.isolation_budget() as budget:
        primeiras = [
            await html_worker.run_isolated(_dorme, 0.3, default="pulou", limit_seconds=5.0)
            for _ in range(2)
        ]
        terceira = await html_worker.run_isolated(_dorme, 0.3, default="pulou", limit_seconds=5.0)

    assert primeiras == ["terminou", "terminou"]
    assert terceira == "pulou"
    assert not budget.tripped  # esgotou o orçamento, sem estouro de prazo


async def test_dominio_hostil_nao_faz_os_honestos_esperarem(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2 hostis (cada um com 6 páginas que estouram) e 8 honestos em 2 slots (starve.py)."""
    await asyncio.gather(*_aquece())  # type: ignore[arg-type]
    monkeypatch.setattr(html_worker, "TIMEOUT_SECONDS", 1.0)
    fim: dict[str, float] = {}
    perdidas: dict[str, int] = {}

    async def dominio(nome: str, chamadas: int, custo: float) -> None:
        inicio = time.perf_counter()
        perdidas[nome] = 0
        with html_worker.isolation_budget():
            for _ in range(chamadas):
                r = await html_worker.run_isolated(_dorme, custo, default="pulou")
                perdidas[nome] += r == "pulou"
        fim[nome] = time.perf_counter() - inicio

    await asyncio.gather(
        *[dominio(f"hostil{i}", 6, 60.0) for i in range(2)],
        *[dominio(f"honesto{i}", 4, 0.1) for i in range(8)],
    )

    assert all(perdidas[f"hostil{i}"] == 6 for i in range(2))
    assert all(perdidas[f"honesto{i}"] == 0 for i in range(8))
    # sem o disjuntor cada hostil prenderia um slot por 6 x 1 s antes de os honestos andarem
    assert max(fim[f"honesto{i}"] for i in range(8)) < 4.0
