from __future__ import annotations

import json
import subprocess
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import urlopen
from unittest.mock import patch

from aiscalper.daemon import RuntimeStatus, execute_cycle, make_handler, read_int


class RuntimeStatusTests(unittest.TestCase):
    def test_startup_is_alive_but_not_ready(self) -> None:
        status = RuntimeStatus(poll_seconds=120, cycle_timeout=900)
        snapshot = status.snapshot()
        self.assertTrue(snapshot["alive"])
        self.assertEqual(snapshot["state"], "starting")
        self.assertIsNone(snapshot["last_exit_code"])

    def test_successful_cycle_is_ready(self) -> None:
        status = RuntimeStatus(poll_seconds=120, cycle_timeout=900)
        status.cycle_started()
        status.cycle_completed(0)
        snapshot = status.snapshot()
        self.assertTrue(snapshot["alive"])
        self.assertEqual(snapshot["state"], "running")
        self.assertEqual(snapshot["last_exit_code"], 0)
        self.assertEqual(snapshot["cycles_completed"], 1)

    def test_failed_cycle_is_degraded_but_daemon_stays_alive(self) -> None:
        status = RuntimeStatus(poll_seconds=120, cycle_timeout=900)
        status.cycle_started()
        status.cycle_completed(1)
        snapshot = status.snapshot()
        self.assertTrue(snapshot["alive"])
        self.assertEqual(snapshot["state"], "degraded")
        self.assertEqual(snapshot["consecutive_failures"], 1)
        self.assertEqual(snapshot["cycles_failed"], 1)

    def test_success_after_failure_resets_failure_streak(self) -> None:
        status = RuntimeStatus(poll_seconds=120, cycle_timeout=900)
        status.cycle_completed(1)
        status.cycle_completed(0)
        snapshot = status.snapshot()
        self.assertEqual(snapshot["consecutive_failures"], 0)
        self.assertEqual(snapshot["cycles_failed"], 1)
        self.assertEqual(snapshot["state"], "running")

    def test_research_endpoint_exposes_only_sanitized_fields(self) -> None:
        status = RuntimeStatus(poll_seconds=120, cycle_timeout=900)
        status.update_research([
            {"event_id": "e1", "symbol": "AAPL", "headline": "AAPL earnings beat", "api_key": "must-not-appear"}
        ])
        rendered = json.dumps(status.research_snapshot())
        self.assertNotIn("api_key", rendered)
        self.assertIn("AAPL", rendered)

    def test_health_and_ready_http_routes(self) -> None:
        status = RuntimeStatus(poll_seconds=120, cycle_timeout=900)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(status))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(base + "/health", timeout=2) as response:
                self.assertEqual(response.status, 200)
                self.assertTrue(json.loads(response.read())["alive"])
            with self.assertRaises(HTTPError) as error:
                urlopen(base + "/ready", timeout=2)
            self.assertEqual(error.exception.code, 503)

            status.cycle_completed(0)
            with urlopen(base + "/ready", timeout=2) as response:
                self.assertEqual(response.status, 200)
                self.assertTrue(json.loads(response.read())["alive"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


class DaemonConfigurationTests(unittest.TestCase):
    @patch.dict("os.environ", {"AISCALPER_TEST_INT": "45"})
    def test_read_int_accepts_in_range_value(self) -> None:
        self.assertEqual(read_int("AISCALPER_TEST_INT", 10, 30, 60), 45)

    @patch.dict("os.environ", {"AISCALPER_TEST_INT": "999"})
    def test_read_int_rejects_out_of_range_value(self) -> None:
        with self.assertRaises(SystemExit):
            read_int("AISCALPER_TEST_INT", 10, 30, 60)

    @patch("aiscalper.daemon.subprocess.run", side_effect=subprocess.TimeoutExpired("engine", 1))
    def test_cycle_timeout_raises_for_supervisor_restart(self, _mock_run) -> None:
        with self.assertRaises(SystemExit) as error:
            execute_cycle(1)
        self.assertEqual(error.exception.code, 124)


if __name__ == "__main__":
    unittest.main()
