from __future__ import annotations
import threading,unittest,urllib.request
from cleanpressure.app import CleanPressureApplication
from cleanpressure.http_api import build_server
from cleanpressure.pressure_replay import PressureReplay,scenario_rows,deltas
class TestPressureReplay(unittest.TestCase):
    def test_partial(self):self.assertIsNone(deltas(scenario_rows())["values"]["D"])
    def test_complete(self):self.assertEqual(deltas(scenario_rows(complete=True))["values"]["D"],"10")
    def test_fuzz(self):self.assertTrue(PressureReplay().fuzz(4).passed)
    def test_bench(self):
        r=PressureReplay().bench(100);self.assertEqual(r["items"],100);self.assertGreater(r["throughput_per_second"],0)
    def test_demo(self):
        with CleanPressureApplication() as app:
            r = app.demo()
        self.assertEqual(r["policy"]["strategy"], "zone_scoped")
        self.assertTrue(r["strategy_switch_blocked"])
        self.assertEqual(
            r["partial_release"]["plan"]["actions"][0]["zone_id"], "A"
        )
        self.assertEqual(
            [x["zone_id"] for x in r["partial_release"]["plan"]["actions"]],
            ["A", "B", "C"],
        )
        self.assertEqual(
            [x["zone_id"] for x in r["incremental_release"]["plan"]["actions"]],
            ["D"],
        )
        self.assertTrue(r["first_open"]["receipt"]["zones"] == ["A", "B", "C"])
        self.assertTrue(r["replayed_open"]["receipt"]["replayed"])
        self.assertTrue(r["drift_invariance"]["offset_invariant"])
        self.assertTrue(r["rule_rollback_refused"])
        self.assertIn("D", r["historical_receipt_after_rollback"]["zones"])
    def test_http(self):
        with CleanPressureApplication() as app:
            s=build_server(app,"127.0.0.1",0);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            with urllib.request.urlopen(f"http://127.0.0.1:{s.server_address[1]}/healthz",timeout=2) as x:self.assertEqual(x.status,200)
            s.shutdown();s.server_close();t.join(timeout=1)
    def test_report(self):
        r=PressureReplay().report(scenario_rows());self.assertEqual(r["values"]["A"],"12");self.assertIn("D",r["missing"])
    def test_lines(self):self.assertIn("A:12",PressureReplay().lines(scenario_rows()))
if __name__=="__main__":unittest.main()
