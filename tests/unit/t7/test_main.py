"""Sinais do `python -m app.worker` (T7-28; R22). Sem processo real, sem banco."""

from __future__ import annotations

import asyncio
import importlib
from collections.abc import Callable
from typing import Any, cast

import pytest

from app.domain.deps import Deps


def test_primeiro_sinal_aciona_o_evento_e_o_segundo_cancela_o_laco() -> None:
    mod = importlib.import_module("app.worker.__main__")

    async def cenario() -> None:
        stop = asyncio.Event()
        task = asyncio.create_task(asyncio.sleep(60))
        on_signal = mod.make_signal_handler(stop, task)
        on_signal()
        assert stop.is_set()
        await asyncio.sleep(0)
        assert not task.done()
        on_signal()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cenario())


def test_main_segundo_sinal_vira_parada_imediata(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_main` liga os sinais; o segundo cancela `run_worker`, que pede `immediate=True`."""
    mod = importlib.import_module("app.worker.__main__")
    handlers_registrados: list[Callable[[], None]] = []
    eventos: list[str] = []

    async def run_worker_falso(deps: Any, handlers: Any, *, stop: asyncio.Event) -> None:
        await stop.wait()
        eventos.append("stop")
        try:
            await asyncio.sleep(60)  # desligamento gracioso preso
        except asyncio.CancelledError:
            eventos.append("immediate")
            raise

    loop_cls = type(asyncio.new_event_loop())

    def add_signal_handler(self: Any, sig: int, callback: Callable[[], None], *a: Any) -> None:
        handlers_registrados.append(callback)

    monkeypatch.setattr(mod, "build_deps", lambda: object())
    monkeypatch.setattr(mod, "build_handlers", lambda deps: {})
    monkeypatch.setattr(mod, "run_worker", run_worker_falso)
    monkeypatch.setattr(loop_cls, "add_signal_handler", add_signal_handler)

    async def cenario() -> None:
        principal = asyncio.create_task(mod._main())
        for _ in range(5):
            await asyncio.sleep(0)
        assert handlers_registrados
        handlers_registrados[0]()  # primeiro sinal
        for _ in range(5):
            await asyncio.sleep(0)
        assert eventos == ["stop"]
        handlers_registrados[0]()  # segundo sinal
        await asyncio.wait_for(principal, 5)

    asyncio.run(cenario())
    assert eventos == ["stop", "immediate"]


def test_run_worker_cancelado_durante_o_shutdown_pede_parada_imediata() -> None:
    """O segundo sinal (cancelamento) durante o prazo vira `request_shutdown(immediate=True)`."""
    from app.worker import runner

    visto: list[bool] = []
    original = runner.Worker.request_shutdown

    def espia(self: Any, *, immediate: bool = False) -> None:
        visto.append(immediate)
        original(self, immediate=immediate)

    async def shutdown_preso(self: Any) -> None:
        if not self._immediate:
            await asyncio.sleep(60)

    async def cenario() -> None:
        stop = asyncio.Event()
        stop.set()
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(runner.Worker, "request_shutdown", espia)
            mp.setattr(runner.Worker, "shutdown", shutdown_preso)
            mp.setattr(runner.Worker, "start", lambda self: asyncio.sleep(0))
            tarefa = asyncio.create_task(runner.run_worker(cast(Deps, object()), {}, stop=stop))
            for _ in range(5):
                await asyncio.sleep(0)
            tarefa.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(tarefa, 5)

    asyncio.run(cenario())
    assert visto == [True]
