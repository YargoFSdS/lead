"""Isolamento do trabalho sobre HTML de terceiros num processo filho (spec 04 R29).

Parse, extração, seleção de links e `page_needs_js` rodam num `ProcessPoolExecutor` da stdlib cujo
worker tem limite de memória (`RLIMIT_AS`) e cada chamada tem prazo de parede. Estouro de tempo ou
de memória mata o worker e devolve o valor `default` do chamador (a página vira
`skipped_oversized`), sem travar o processo principal nem deixar o filho preso.

O "pool" são `SLOTS` executores de um worker cada. A chamada adquire um slot ANTES de começar o
prazo (tempo de fila não conta) e, no estouro, só o executor daquela chamada é morto e recriado: as
vizinhas em voo seguem intactas. Cancelamento (desligamento) também mata o filho da chamada;
`shutdown_pool()` mata todos. Quem chama hoje é o `atexit` deste módulo; o worker da T7 deve
chamá-la no desligamento quando houver a integração (pendência registrada na entrega da T4).

Cada rastreio de domínio abre `isolation_budget()`: depois do primeiro estouro (prazo, memória ou
morte do worker) as demais chamadas daquele domínio pulam o processo e devolvem o `default`, e o
tempo isolado acumulado do domínio tem teto (`DOMAIN_BUDGET_SECONDS`). Um domínio hostil não
ocupa os slots por dezenas de segundos enquanto os honestos esperam.

Não há API pública para configurar em produção: os padrões abaixo valem. Os testes trocam o pool
por execução em linha com `use_inline()`.

Por que processo e não `to_thread`: uma thread presa em código C (o parser) não se mata e a memória
dela é a do processo principal.
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import math
import multiprocessing
import resource
from collections.abc import Callable, Iterator
from concurrent.futures import BrokenExecutor, ProcessPoolExecutor
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from typing import Any, Final

SLOTS: Final = 2  # executores de 1 worker cada = chamadas simultâneas em filhos
# Espaço de endereçamento por worker. 512 MiB: a página de 2.600 filiais e a partida do worker
# (imports do extrator) cabem com folga; o teto de nós/tags limita o resto.
MEMORY_LIMIT_BYTES: Final = 512 * (1 << 20)
TIMEOUT_SECONDS: Final = 10.0  # prazo de parede por chamada (sem fila), incluindo a partida

# Tempo de CPU por chamada no filho (RLIMIT_CPU, relativo ao que o worker já gastou): laço de CPU
# que o prazo de parede não pega por falta de relógio (ex.: worker sufocado) também é morto.
CPU_LIMIT_SECONDS: Final = 30
# Orçamento acumulado de tempo isolado por rastreio de domínio (soma das chamadas, sem a fila).
DOMAIN_BUDGET_SECONDS: Final = 20.0

_inline: bool = False


@dataclass(slots=True)
class IsolationBudget:
    """Estado de um rastreio de domínio: tempo isolado gasto e se o disjuntor abriu."""

    spent: float = 0.0
    tripped: bool = False

    def exhausted(self) -> bool:
        return self.tripped or self.spent >= DOMAIN_BUDGET_SECONDS


_budget: ContextVar[IsolationBudget | None] = ContextVar("html_isolation_budget", default=None)


@contextlib.contextmanager
def isolation_budget() -> Iterator[IsolationBudget]:
    """Escopo de um rastreio de domínio; as chamadas de `run_isolated` dentro dele o dividem."""
    budget = IsolationBudget()
    token = _budget.set(budget)
    try:
        yield budget
    finally:
        _budget.reset(token)


class _Slot:
    """Um executor de 1 worker, criado sob demanda e recriado depois de morto."""

    def __init__(self) -> None:
        self.executor: ProcessPoolExecutor | None = None

    def get(self) -> ProcessPoolExecutor:
        if self.executor is None:
            self.executor = ProcessPoolExecutor(
                max_workers=1,
                mp_context=multiprocessing.get_context("spawn"),
                initializer=_init_worker,
                initargs=(MEMORY_LIMIT_BYTES,),
            )
        return self.executor

    def kill(self) -> None:
        """Mata o worker deste slot e descarta o executor (só ele; sem tocar nos vizinhos)."""
        executor, self.executor = self.executor, None
        if executor is None:
            return
        for process in list(executor._processes.values()):
            with contextlib.suppress(Exception):  # o processo pode já ter terminado
                process.kill()
        with contextlib.suppress(Exception):
            executor.shutdown(wait=False)


class _Pool:
    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.slots = [_Slot() for _ in range(SLOTS)]
        self.idle: asyncio.Queue[_Slot] = asyncio.Queue()
        for slot in self.slots:
            self.idle.put_nowait(slot)


_pool: _Pool | None = None


def use_inline(enabled: bool) -> None:
    """Testes: executa em linha (numa thread) em vez de num processo filho."""
    global _inline
    _inline = enabled
    if enabled:
        shutdown_pool()


def _init_worker(memory_bytes: int) -> None:
    """Roda no filho: limita o espaço de endereçamento (nunca acima do limite já herdado)."""
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = memory_bytes if hard == resource.RLIM_INFINITY else min(memory_bytes, hard)
    resource.setrlimit(resource.RLIMIT_AS, (cap, hard))


def _guarded[T](call: Callable[[], T]) -> T:
    """Roda no filho: limita o CPU desta chamada (soma do que o worker já usou + o limite)."""
    usage = resource.getrusage(resource.RUSAGE_SELF)
    cap = math.ceil(usage.ru_utime + usage.ru_stime) + CPU_LIMIT_SECONDS
    _, hard = resource.getrlimit(resource.RLIMIT_CPU)
    if hard != resource.RLIM_INFINITY:
        cap = min(cap, hard)
    resource.setrlimit(resource.RLIMIT_CPU, (cap, hard))
    return call()


def _get_pool() -> _Pool:
    global _pool
    loop = asyncio.get_running_loop()
    if _pool is not None and _pool.loop is not loop:
        shutdown_pool()  # a fila é presa ao loop; outro loop (testes) recomeça do zero
    if _pool is None:
        _pool = _Pool(loop)
    return _pool


def shutdown_pool() -> None:
    """Mata todos os workers e descarta o pool (idempotente).

    Quem chama hoje é o `atexit` deste módulo; o worker da T7 passa a chamar no desligamento
    quando houver integração.
    """
    global _pool
    pool, _pool = _pool, None
    if pool is None:
        return
    for slot in pool.slots:
        slot.kill()


def _discard_pool() -> None:
    shutdown_pool()


atexit.register(shutdown_pool)


async def run_isolated[T](
    fn: Callable[..., T],
    *args: Any,
    default: T,
    limit_seconds: float | None = None,
    **kwargs: Any,
) -> T:
    """Executa `fn(*args, **kwargs)` isolado; estouro de tempo ou memória devolve `default`.

    `fn` e os argumentos precisam ser picklable (função de módulo, dados simples). Exceção comum
    de `fn` propaga (é bug); só tempo, memória e morte do worker viram `default`. O prazo começa
    depois de obter o slot. Cancelar a chamada mata o filho dela.
    """
    call = partial(fn, *args, **kwargs)
    if _inline:
        return await asyncio.to_thread(call)
    budget = _budget.get()
    if budget is not None and budget.exhausted():
        return default  # disjuntor aberto ou orçamento do domínio esgotado: nem tenta
    limit = TIMEOUT_SECONDS if limit_seconds is None else limit_seconds
    pool = _get_pool()
    loop = asyncio.get_running_loop()
    slot = await pool.idle.get()  # fila sem prazo: só a execução é cronometrada
    started = loop.time()
    try:
        for attempt in (1, 2):
            future = loop.run_in_executor(slot.get(), partial(_guarded, call))
            try:
                return await asyncio.wait_for(future, limit)
            except TimeoutError:
                slot.kill()
                _trip(budget)
                return default
            except MemoryError:
                _trip(budget)
                return default
            except BrokenExecutor:
                # O worker morreu (memória, CPU, falha do parser). Uma nova tentativa limpa; se
                # repetir, a página é a causa.
                slot.kill()
                if attempt == 2:
                    _trip(budget)
                    return default
            except asyncio.CancelledError:
                slot.kill()  # desligamento: não deixa o filho rodando
                raise
        return default  # pragma: no cover
    finally:
        if budget is not None:
            budget.spent += loop.time() - started
        pool.idle.put_nowait(slot)


def _trip(budget: IsolationBudget | None) -> None:
    if budget is not None:
        budget.tripped = True
