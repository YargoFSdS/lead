"""Ponto de entrada do worker: `python -m app.worker` (spec 00 §5.9)."""

from __future__ import annotations

import asyncio
import signal

from app.core.logging import configure_logging, get_logger
from app.wiring import build_deps, build_handlers
from app.worker.runner import run_worker

logger = get_logger(__name__)


async def _main() -> None:
    deps = build_deps()
    handlers = build_handlers(deps)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    logger.info("worker.started")
    await run_worker(deps, handlers, stop=stop)
    logger.info("worker.stopped")


def main() -> None:
    configure_logging()
    asyncio.run(_main())


if __name__ == "__main__":
    main()
