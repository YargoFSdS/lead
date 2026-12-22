"""R29: o trabalho sobre HTML roda num processo filho com prazo e limite de memória."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime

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
