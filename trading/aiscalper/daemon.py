from __future__ import annotations

import fcntl
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .engine import load_state, state_cipher

LOG = logging.getLogger("aiscalper.daemon")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise SystemExit(f"{name} must be an integer.") from exc
    if not minimum <= value <= maximum:
        raise SystemExit(f"{name} must be between {minimum} and {maximum}.")
    return value


class RuntimeStatus:
    def __init__(self, poll_seconds: int, cycle_timeout: int):
        self.poll_seconds = poll_seconds
        self.cycle_timeout = cycle_timeout
        self.started_monotonic = time.monotonic()
        self.lock = threading.Lock()
        self.cycles_completed = 0
        self.cycles_failed = 0
        self.consecutive_failures = 0
        self.last_started_at: str | None = None
        self.last_completed_at: str | None = None
        self.last_exit_code: int | None = None
        self.last_completed_monotonic: float | None = None
        self.research_events: list[dict[str, Any]] = []

    @property
    def stale_after(self) -> int:
        return max(self.poll_seconds * 4, self.cycle_timeout + self.poll_seconds)

    def cycle_started(self) -> None:
        with self.lock:
            self.last_started_at = utc_now()

    def cycle_completed(self, exit_code: int) -> None:
        with self.lock:
            self.cycles_completed += 1
            self.last_completed_at = utc_now()
            self.last_completed_monotonic = time.monotonic()
            self.last_exit_code = int(exit_code)
            if exit_code == 0:
                self.consecutive_failures = 0
            else:
                self.cycles_failed += 1
                self.consecutive_failures += 1

    def update_research(self, events: list[dict[str, Any]]) -> None:
        safe_fields = (
            "event_id", "symbol", "direction", "category", "score", "headline",
            "published_at", "first_seen_at", "last_seen_at", "observations",
            "news_domains", "primary_sources", "source_urls",
        )
        with self.lock:
            self.research_events = [
                {key: event.get(key) for key in safe_fields}
                for event in events[-25:]
            ]

    def research_snapshot(self) -> dict[str, Any]:
        with self.lock:
            events = [dict(event) for event in self.research_events]
        return {
            "service": "AISCALPER",
            "paper_only": True,
            "count_returned": len(events),
            "events": list(reversed(events)),
        }

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            now = time.monotonic()
            uptime = int(now - self.started_monotonic)
            age = (
                None if self.last_completed_monotonic is None
                else int(now - self.last_completed_monotonic)
            )
            startup_expired = (
                self.last_completed_monotonic is None and uptime > self.stale_after
            )
            stale = (age is not None and age > self.stale_after) or startup_expired
            if stale:
                state = "stale"
            elif self.last_exit_code is None:
                state = "starting"
            elif self.last_exit_code == 0:
                state = "running"
            else:
                state = "degraded"
            return {
                "service": "AISCALPER",
                "state": state,
                "alive": not stale,
                "paper_only": True,
                "uptime_seconds": uptime,
                "poll_seconds": self.poll_seconds,
                "cycle_timeout_seconds": self.cycle_timeout,
                "cycles_completed": self.cycles_completed,
                "cycles_failed": self.cycles_failed,
                "consecutive_failures": self.consecutive_failures,
                "last_started_at": self.last_started_at,
                "last_completed_at": self.last_completed_at,
                "last_exit_code": self.last_exit_code,
                "seconds_since_last_cycle": age,
                "research_events_in_memory": len(self.research_events),
            }


def make_handler(status: RuntimeStatus) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, sort_keys=True).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            snapshot = status.snapshot()
            if self.path == "/health":
                self._reply(200 if snapshot["alive"] else 503, snapshot)
            elif self.path == "/ready":
                ready = snapshot["alive"] and snapshot["last_exit_code"] == 0
                self._reply(200 if ready else 503, {**snapshot, "ready": ready})
            elif self.path == "/status":
                self._reply(200, snapshot)
            elif self.path == "/research":
                self._reply(200, status.research_snapshot())
            else:
                self._reply(404, {"error": "not_found"})

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    return Handler


def acquire_singleton_lock(path: str) -> Any:
    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        handle.close()
        raise SystemExit(
            "Another AISCALPER daemon already holds this state volume's lock; refusing a second trader."
        ) from exc
    return handle


def execute_cycle(timeout_seconds: int) -> int:
    """Run the broker cycle in a child process with a hard timeout."""
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "aiscalper.engine"],
            check=False,
            timeout=timeout_seconds,
        )
        return int(completed.returncode)
    except subprocess.TimeoutExpired as exc:
        LOG.critical(
            "Trading cycle exceeded %ss; terminating the daemon so Docker restarts it. "
            "The next cycle will reconcile broker positions and orders before any entry.",
            timeout_seconds,
        )
        raise SystemExit(124) from exc


def main() -> int:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    poll_seconds = read_int("AISCALPER_POLL_SECONDS", 120, 30, 3600)
    max_backoff = read_int(
        "AISCALPER_MAX_BACKOFF_SECONDS", 900, poll_seconds, 86400
    )
    cycle_timeout = read_int("AISCALPER_CYCLE_TIMEOUT_SECONDS", 900, 60, 7200)
    health_port = read_int("AISCALPER_HEALTH_PORT", 8080, 1, 65535)

    if not os.getenv("APCA_API_KEY_ID", "").strip() or not os.getenv("APCA_API_SECRET_KEY", "").strip():
        raise SystemExit("Missing Alpaca paper credentials; daemon will not start.")
    try:
        state_cipher()
        initial_state = load_state()  # Authenticate the existing ledger before declaring readiness.
    except Exception as exc:
        raise SystemExit(f"Encrypted-state configuration/ledger validation failed: {exc}") from exc

    lock_path = os.getenv("AISCALPER_LOCK_PATH", "/data/aiscalper.lock")
    lock_handle = acquire_singleton_lock(lock_path)
    stop = threading.Event()
    status = RuntimeStatus(poll_seconds, cycle_timeout)
    status.update_research(initial_state.get("research_events", []))

    def request_stop(signum: int, _frame: Any) -> None:
        LOG.info("Received signal %s; stopping after the current broker cycle.", signum)
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    server = ThreadingHTTPServer(("0.0.0.0", health_port), make_handler(status))
    server.daemon_threads = True
    server_thread = threading.Thread(
        target=server.serve_forever,
        name="aiscalper-health",
        daemon=True,
    )
    server_thread.start()

    backoff = poll_seconds
    LOG.info(
        "AISCALPER daemon started: PAPER ONLY; poll=%ss; max_backoff=%ss; cycle_timeout=%ss; health_port=%s.",
        poll_seconds, max_backoff, cycle_timeout, health_port,
    )
    try:
        while not stop.is_set():
            status.cycle_started()
            started = time.monotonic()
            try:
                exit_code = execute_cycle(cycle_timeout)
            except SystemExit:
                raise
            except Exception:
                LOG.exception("Could not launch trading cycle.")
                exit_code = 1

            try:
                persisted_state = load_state()
                status.update_research(persisted_state.get("research_events", []))
            except Exception:
                LOG.exception("Could not refresh research status from encrypted state.")
                if exit_code == 0:
                    exit_code = 1

            status.cycle_completed(exit_code)
            if exit_code == 0:
                backoff = poll_seconds
            else:
                backoff = min(max_backoff, max(poll_seconds, backoff * 2))
                LOG.error("Trading cycle returned %s; next retry in %ss.", exit_code, backoff)

            elapsed = time.monotonic() - started
            sleep_for = max(1, backoff - elapsed)
            LOG.info("Next scan in %ss; service remains online.", int(sleep_for))
            stop.wait(sleep_for)
    finally:
        server.shutdown()
        server.server_close()
        lock_handle.close()
        LOG.info("AISCALPER daemon stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
