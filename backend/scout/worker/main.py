"""Standalone entry point for the Talent Market Scout LangGraph worker container/process."""

from __future__ import annotations

import asyncio
import signal

import structlog

from scout.settings import get_settings
from scout.storage.database import DatabaseManager
from scout.worker.runner import ScoutWorker

log = structlog.get_logger(__name__)


async def run_worker_main() -> None:
    settings = get_settings()
    db = DatabaseManager(settings=settings)
    worker = ScoutWorker(db=db, settings=settings)

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.stop)

    log.info("scout_worker_starting", worker_id=worker.worker_id)
    try:
        await worker.run_forever()
    finally:
        await db.close()
        log.info("scout_worker_stopped", worker_id=worker.worker_id)


def main() -> None:
    asyncio.run(run_worker_main())


if __name__ == "__main__":
    main()
