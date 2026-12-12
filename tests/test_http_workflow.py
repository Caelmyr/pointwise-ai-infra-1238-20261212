"""HTTP acceptance: the duty workflow exposed over the stdlib HTTP server."""
from __future__ import annotations
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from cleanpressure.app import CleanPressureApplication
from cleanpressure.http_api import build_server
from cleanpressure.pressure_replay import scenario_rows


class HttpClient:
    def __init__(self, base):
        self.base = base

    def request(self, method, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.base + path, data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(req, timeout=3) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())


class TestHttpAcceptance(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "http.sqlite3"
        self.app = CleanPressureApplication(self.db)
        self.app.bootstrap("v1")
        self.server = build_server(self.app, "127.0.0.1", 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.http = HttpClient(
            f"http://127.0.0.1:{self.server.server_address[1]}"
        )

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.app.close()
        self.tmp.cleanup()

    def test_policy_endpoint_pins_strategy(self):
        status, body = self.http.request("GET", "/api/policy")
        self.assertEqual(status, 200)
        self.assertEqual(body["strategy"], "zone_scoped")
        self.assertFalse(body["selectable"])

    def test_full_workflow(self):
        status, plan1 = self.http.request(
            "POST", "/api/pressure/plan", {"rows": scenario_rows()}
        )
        self.assertEqual(status, 201)
        pid1 = plan1["plan"]["plan_id"]
        self.assertEqual(
            [a["zone_id"] for a in plan1["plan"]["actions"]], ["A", "B", "C"]
        )

        # Strategy switching through the request body is refused.
        status, body = self.http.request(
            "POST", "/api/pressure/plan",
            {"rows": scenario_rows(), "strategy": "suite"},
        )
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "strategy_not_selectable")

        # First open creates receipts; second open is an idempotent replay.
        status, opened = self.http.request(
            "POST", f"/api/releases/{pid1}/open"
        )
        self.assertEqual(status, 200)
        self.assertFalse(opened["receipt"]["replayed"])
        status, replay = self.http.request(
            "POST", f"/api/releases/{pid1}/open"
        )
        self.assertTrue(replay["receipt"]["replayed"])

        # Sealed and unknown zones are denied admission.
        status, denied = self.http.request(
            "POST", f"/api/releases/{pid1}/authorize/D"
        )
        self.assertEqual(status, 403)
        self.assertEqual(denied["reason"], "sealed_zone")

        # D completes: only an incremental D plan is produced.
        status, plan2 = self.http.request(
            "POST", "/api/pressure/plan",
            {"rows": scenario_rows(complete=True)},
        )
        self.assertEqual(
            [a["zone_id"] for a in plan2["plan"]["actions"]], ["D"]
        )
        pid2 = plan2["plan"]["plan_id"]
        self.http.request("POST", f"/api/releases/{pid2}/open")

        # Rule rollback rejects the old v1 plan but history stays readable.
        status, _ = self.http.request(
            "POST", "/api/rules/v2/register", {"activate": True}
        )
        self.assertEqual(status, 200)
        status, stale = self.http.request(
            "POST", f"/api/releases/{pid1}/open"
        )
        self.assertEqual(status, 409)
        self.assertEqual(stale["error"], "stale_generation")
        status, receipt = self.http.request(
            "GET", f"/api/releases/{pid1}/receipt"
        )
        self.assertEqual(status, 200)
        self.assertEqual(receipt["zones"], ["A", "B", "C"])


if __name__ == "__main__":
    unittest.main()
