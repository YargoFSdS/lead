"""Isolamento do trabalho sobre HTML de terceiros num processo filho (spec 04 R29).

Parse, extração, seleção de links e `page_needs_js` rodam num `ProcessPoolExecutor` da stdlib cujo
worker tem limite de memória (`RLIMIT_AS`) e cada chamada tem prazo de parede. Estouro de tempo ou
de memória mata o worker, recicla o pool e devolve o valor `default` do chamador (a página vira
`skipped_oversized`), sem travar o processo principal nem deixar o filho preso.

Não há API pública para configurar em produção: os padrões abaixo valem. Os testes trocam o pool
por execução em linha com `use_inline()`.

Por que processo e não `to_thread`: uma thread presa em código C (o parser) não se mata e a memória
dela é a do processo principal.
"""

from __future__ import annotations

import asyncio
import contextlib
import multiprocessing
import resource
from collections.abc import Callable
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor
from functools import partial
from typing import Any, Final

WORKERS: Final = 2
MEMORY_LIMIT_BYTES: Final = 1 << 30  # 1 GiB de espaço de endereçamento por worker
TIMEOUT_SECONDS: Final = 10.0  # prazo de parede por chamada, incluindo a partida do worker

_pool: ProcessPoolExecutor | None = None
_inline: bool = False


def use_inline(enabled: bool) -> None:
    """Testes: executa em linha (numa thread) em vez de num processo filho."""
    global _inline
    _inline = enabled
    if enabled:
        _discard_pool()


def _init_worker(memory_bytes: int) -> None:
    """Roda no filho: limita o espaço de endereçamento (nunca acima do limite já herdado)."""
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = memory_bytes if hard == resource.RLIM_INFINITY else min(memory_bytes, hard)
    resource.setrlimit(resource.RLIMIT_AS, (cap, hard))


def _get_pool() -> ProcessPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(
            max_workers=WORKERS,
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_init_worker,
            initargs=(MEMORY_LIMIT_BYTES,),
        )
    return _pool


def _discard_pool() -> None:
    """Mata os workers e descarta o pool; o próximo uso cria um novo."""
    global _pool
    pool, _pool = _pool, None
    if pool is None:
        return
    for process in list(pool._processes.values()):
        with contextlib.suppress(Exception):  # o processo pode já ter terminado
            process.kill()
    pool.shutdown(wait=False, cancel_futures=True)


async def run_isolated[T](
    fn: Callable[..., T],
    *args: Any,
    default: T,
    limit_seconds: float | None = None,
    **kwargs: Any,
) -> T:
    """Executa `fn(*args, **kwargs)` isolado; estouro de tempo ou memória devolve `default`.

    `fn` e os argumentos precisam ser picklable (função de módulo, dados simples). Exceção comum
    de `fn` propaga (é bug); só tempo, memória e morte do worker viram `default`.
    """
    call = partial(fn, *args, **kwargs)
    if _inline:
        return await asyncio.to_thread(call)
    limit = TIMEOUT_SECONDS if limit_seconds is None else limit_seconds
    loop = asyncio.get_running_loop()
    for attempt in (1, 2):
        pool = _get_pool()
        try:
            return await asyncio.wait_for(loop.run_in_executor(pool, call), limit)
        except TimeoutError:
            if _pool is pool:
                _discard_pool()
            return default
        except MemoryError:
            return default
        except BrokenExecutor:
            # O worker morreu (memória, falha do parser) ou foi morto por outra chamada que
            # estourou o prazo. Uma nova tentativa limpa; se repetir, a página é a causa.
            if _pool is pool:
                _discard_pool()
            if attempt == 2:
                return default
    return default  # pragma: no cover
