"""Entry point for `python -m runner`.

The runner has no features yet. It starts, logs that it is idle, and waits for a stop signal,
so the Compose stack has a runner container from day one.
"""

from __future__ import annotations

import logging
import signal
import threading

logger = logging.getLogger("runner")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    stop_requested = threading.Event()
    for stop_signal in (signal.SIGTERM, signal.SIGINT):
        signal.signal(stop_signal, lambda _signum, _frame: stop_requested.set())

    logger.info("Runner started. No features yet; idle until stopped.")
    stop_requested.wait()
    logger.info("Runner stopped.")


if __name__ == "__main__":
    main()
