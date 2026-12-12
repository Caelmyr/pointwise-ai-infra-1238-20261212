"""Acceptance B: fixed policy, gate execution and durable receipts."""
from __future__ import annotations
import tempfile
import unittest
from pathlib import Path

from cleanpressure.app import CleanPressureApplication
from cleanpressure.release_policy import RELEASE_STRATEGY, PolicyError, resolve_strategy
from cleanpressure.pressure_replay import scenario_rows
from cleanpressure.release_ledger import ReleaseLedger


class TestObligationBGateWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "accept.sqlite3"
        self.app = CleanPressureApplication(self.db)
        self.app.bootstrap("v1")

    def tearDown(self):
        self.app.close()
        self.tmp.cleanup()

    def test_policy_is_fixed_and_not_switchable(self):
        self.assertEqual(RELEASE_STRATEGY, "zone_scoped")
        self.assertEqual(resolve_strategy(None), "zone_scoped")
        self.assertEqual(resolve_strategy("zone_scoped"), "zone_scoped")
        with self.assertRaises(PolicyError):
            resolve_strategy("suite")
        with self.assertRaises(PolicyError):
            self.app.prepare(scenario_rows(), "v1", "suite")

    def test_partial_release_holds_d(self):
        result = self.app.prepare(scenario_rows(), "v1")
        self.assertEqual(result["policy"]["strategy"], "zone_scoped")
        self.assertEqual(result["plan"]["strategy"], "zone_scoped")
        self.assertEqual(
            [a["zone_id"] for a in result["plan"]["actions"]], ["A", "B", "C"]
        )
        self.assertEqual(result["plan"]["sealed_zones"], ["D"])
        self.assertEqual(result["scope"], ["A", "B", "C", "D"])

    def test_open_and_idempotent_replay(self):
        plan = self.app.prepare(scenario_rows(), "v1")
        pid = plan["plan"]["plan_id"]
        first = self.app.open(pid)
        self.assertFalse(first["receipt"]["replayed"])
        self.assertEqual(first["receipt"]["zones"], ["A", "B", "C"])
        replay = self.app.open(pid)
        self.assertTrue(replay["receipt"]["replayed"])
        self.assertEqual(replay["receipt"]["zones"], ["A", "B", "C"])
        self.assertEqual(len(self.app.accesses(pid)), 3)

    def test_sealed_and_wrong_zone_admission_denied(self):
        pid = self.app.prepare(scenario_rows(), "v1")["plan"]["plan_id"]
        self.app.open(pid)
        sealed = self.app.authorize(pid, "D")
        self.assertFalse(sealed["allowed"])
        self.assertEqual(sealed["reason"], "sealed_zone")
        wrong = self.app.authorize(pid, "E")
        self.assertFalse(wrong["allowed"])
        self.assertEqual(wrong["reason"], "zone_not_released")
        good = self.app.authorize(pid, "A")
        self.assertTrue(good["allowed"])

    def test_incremental_d_release_keeps_prior_receipt(self):
        first = self.app.prepare(scenario_rows(), "v1")
        pid1 = first["plan"]["plan_id"]
        self.app.open(pid1)
        second = self.app.prepare(scenario_rows(complete=True), "v1")
        self.assertEqual(
            [a["zone_id"] for a in second["plan"]["actions"]], ["D"]
        )
        self.assertEqual(second["plan"]["state"], "incremental")
        pid2 = second["plan"]["plan_id"]
        self.assertNotEqual(pid1, pid2)
        self.app.open(pid2)
        # Prior A/B/C receipt is byte-for-byte the same evidence.
        prior = self.app.receipt(pid1)
        self.assertEqual(prior["zones"], ["A", "B", "C"])
        self.assertEqual(self.app.receipt(pid2)["zones"], ["D"])
        self.assertEqual(len(self.app.accesses()), 4)

    def test_restart_preserves_plans_policy_receipts(self):
        first = self.app.prepare(scenario_rows(), "v1")
        pid1 = first["plan"]["plan_id"]
        self.app.open(pid1)
        second = self.app.prepare(scenario_rows(complete=True), "v1")
        pid2 = second["plan"]["plan_id"]
        self.app.open(pid2)
        self.app.close()

        with CleanPressureApplication(self.db) as restarted:
            self.assertEqual(restarted.bootstrap(), "v1")
            self.assertEqual(restarted.receipt(pid1)["zones"], ["A", "B", "C"])
            self.assertEqual(restarted.receipt(pid2)["zones"], ["D"])
            self.assertEqual(
                restarted.l.plan(pid1).strategy, RELEASE_STRATEGY
            )
            # Replaying after restart adds no new door records.
            replay = restarted.open(pid1)
            self.assertTrue(replay["receipt"]["replayed"])
            self.assertEqual(len(restarted.accesses()), 4)

    def test_rule_rollback_rejects_old_plan_but_keeps_history(self):
        first = self.app.prepare(scenario_rows(), "v1")
        pid1 = first["plan"]["plan_id"]
        self.app.open(pid1)
        self.app.register_rule("v2", activate=True)
        with self.assertRaises(Exception):
            self.app.open(pid1)
        # Historical receipt remains readable after the rule rollback.
        history = self.app.receipt(pid1)
        self.assertEqual(history["zones"], ["A", "B", "C"])
        self.assertEqual(history["generation"], "v1")
        # A plan minted under v2 is admissible while v2 is active.
        v2 = self.app.prepare(scenario_rows(complete=True), "v2")
        self.assertEqual(v2["plan"]["generation"], "v2")
        self.app.open(v2["plan"]["plan_id"])
        # Rolling back to v1 makes the v2 plan stale in turn.
        self.app.activate_rule("v1")
        with self.assertRaises(Exception):
            self.app.open(v2["plan"]["plan_id"])

    def test_held_suite_plan_cannot_open(self):
        from cleanpressure.zone_readiness import ReadinessReport, ZoneState
        from cleanpressure.cleanroom_planner import CleanroomPlanner
        from decimal import Decimal
        zones = tuple(
            ZoneState(
                z, z != "D",
                Decimal("12") if z != "D" else None,
                () if z != "D" else ("missing_reference",),
            )
            for z in ("A", "B", "C", "D")
        )
        held = CleanroomPlanner().plan(
            ReadinessReport("r12", zones), "v1", "suite"
        )
        self.app.l.save_plan(held)
        with self.assertRaises(Exception):
            self.app.open(held.plan_id)


if __name__ == "__main__":
    unittest.main()
