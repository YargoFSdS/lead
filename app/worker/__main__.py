"""Ponto de entrada do worker: `python -m app.worker` (spec 00 §5.9)."""

from __future__ import annotations

import asyncio
import signal
import sys
from collections.abc import Callable

from app.core.errors import AppError
from app.core.logging import configure_logging, get_logger
from app.core.settings import get_settings
from app.wiring import build_deps, build_handlers
from app.worker.runner import run_worker

logger = get_logger(__name__)


def make_signal_handler(stop: asyncio.Event, task: asyncio.Task[None]) -> Callable[[], None]:
    """Primeiro sinal: desligamento gracioso. Segundo: cancela `run_worker` (parada imediata)."""
    count = 0

    def on_signal() -> None:
        nonlocal count
        count += 1
        if count == 1:
            stop.set()
        else:
            task.cancel()

    return on_signal


async def _main() -> None:
    deps = build_deps()
    handlers = build_handlers(deps)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(run_worker(deps, handlers, stop=stop))
    on_signal = make_signal_handler(stop, task)
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, on_signal)
    logger.info("worker.started")
    try:
        await task
    except asyncio.CancelledError:
        if not task.cancelled():
            raise  # o cancelamento é do próprio `_main`, não do segundo sinal
    logger.info("worker.stopped")


def _log_level() -> str:
    try:
        return str(get_settings().log_level)
    except Exception:  # configuração inválida: o erro aparece em `_main`, com o código certo
        return "INFO"


def main() -> int:
    configure_logging(_log_level())
    try:
        asyncio.run(_main())
    except AppError as exc:
        sys.stderr.write(f"{exc.code}\n")
        return 1
    except Exception:  # o traceback pode carregar dado pessoal: só o tipo vai ao log
        logger.error("worker.crashed", exc_info=True)
        sys.stderr.write("UNEXPECTED\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
