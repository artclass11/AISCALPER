from __future__ import annotations

import fcntl
import logging
import os
import signal
import sys
import time
from pathlib import Path

from .engine import run

LOG = logging.getLogger("aiscalper.daemon")
STOP = False
LOCK_PATH = Path(os.getenv("AISCALPER_LOCK_PATH", "/data/aiscalper.lock"))
HEARTBEAT_PATH = Path(os.getenv("AISCALPER_HEARTBEAT_PATH", "/tmp/aiscalper-heartbeat"))
POLL_SECONDS = max(30, int(os.getenv("AISCALPER_POLL_SECONDS", "120")))
MAX_BACKOFF_SECONDS = max(POLL_SECONDS, int(os.getenv("AISCALPER_MAX_BACKOFF_SECONDS", "900")))


def request_stop(signum: int, _frame: object) -> None:
    global STOP
    LOG.info("Received signal %s; stopping after current cycle.", signum)
    STOP = True


def acquire_singleton_lock():
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    handle = LOCK_PATH.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise RuntimeError("Another AISCALPER daemon already holds the runtime lock.") from exc
    return handle


def main() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    try:
        lock_handle = acquire_singleton_lock()
    except Exception:
        LOG.exception("Could not acquire singleton lock; refusing to start a second trader.")
        return 2

    backoff = POLL_SECONDS
    LOG.info("AISCALPER 24/7 daemon started; poll interval=%ss.", POLL_SECONDS)
    try:
        while not STOP:
            started = time.monotonic()
            try:
                HEARTBEAT_PATH.parent.mkdir(parents=True, exist_ok=True)
                HEARTBEAT_PATH.touch()
                status = run()
                if status == 0:
                    backoff = POLL_SECONDS
                else:
                    backoff = min(MAX_BACKOFF_SECONDS, max(POLL_SECONDS, backoff * 2))
                    LOG.error("Trading cycle returned %s; next retry in %ss.", status, backoff)
            except Exception:
                backoff = min(MAX_BACKOFF_SECONDS, max(POLL_SECONDS, backoff * 2))
                LOG.exception("Trading cycle crashed; next retry in %ss.", backoff)

            elapsed = time.monotonic() - started
            sleep_for = max(1, backoff - elapsed)
            deadline = time.monotonic() + sleep_for
            while not STOP and time.monotonic() < deadline:
                time.sleep(min(1, deadline - time.monotonic()))
    finally:
        lock_handle.close()
        LOG.info("AISCALPER daemon stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
