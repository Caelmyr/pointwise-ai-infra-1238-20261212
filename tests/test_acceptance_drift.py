"""Acceptance A: drift-diagnosis invariants.

The same paired readings must yield identical corrected deltas, health and
isolation sets under common offset, common positive gain, re-ordering, full
re-send and different micro-batch slicing. Missing references, same-revision
conflicts and sub-floor zones must never masquerade as compliant.
"""
from __future__ import annotations
import unittest
from decimal import Decimal

from cleanpressure.pressure_intake import PressureIntake
from cleanpressure.delta_invariants import DeltaInvariantService
from cleanpressure.zone_readiness import ZoneReadinessGate
from cleanpressure.pressure_replay import PressureReplay, scenario_rows, deltas
from cleanpressure.app import CleanPressureApplication


def diagnose(rows):
    app = CleanPressureApplication()
    try:
        return app.diagnose(rows)
    finally:
        app.close()


def offset(rows, amount):
    out = []
    for row in rows:
        item = dict(row)
        item["main_pa"] = str(Decimal(str(row["main_pa"])) + Decimal(amount))
        item["corridor_pa"] = str(
            Decimal(str(row["corridor_pa"])) + Decimal(amount)
        )
        out.append(item)
    return out


def gain(rows, factor):
    out = []
    for row in rows:
        item = dict(row)
        item["main_pa"] = str(Decimal(str(row["main_pa"])) * Decimal(factor))
        item["corridor_pa"] = str(
            Decimal(str(row["corridor_pa"])) * Decimal(factor)
        )
        if item.get("reference_delta_pa") is not None:
            item["reference_delta_pa"] = str(
                Decimal(str(row["reference_delta_pa"])) * Decimal(factor)
            )
        out.append(item)
    return out


class TestObligationADriftInvariants(unittest.TestCase):
    def setUp(self):
        self.base = scenario_rows()
        self.complete = scenario_rows(complete=True)

    def _signature(self, rows):
        payload = diagnose(rows)
        return (
            tuple((d["zone_id"], d["corrected"], d["state"]) for d in payload["deltas"]),
            tuple(payload["isolation"]["ready"]),
            tuple(payload["isolation"]["sealed"]),
        )

    def test_canonical_values(self):
        payload = diagnose(self.base)
        values = {d["zone_id"]: d["corrected"] for d in payload["deltas"]}
        self.assertEqual(values, {"A": "12", "B": "15", "C": "18", "D": None})
        self.assertEqual(payload["healthy"], ["A", "B", "C"])
        self.assertEqual(payload["isolation"]["sealed"], ["D"])

    def test_common_100pa_offset_invariant(self):
        self.assertEqual(
            self._signature(offset(self.base, "100")), self._signature(self.base)
        )

    def test_common_positive_gain_keeps_decisions(self):
        baseline = diagnose(self.base)
        gained = diagnose(gain(self.base, "3"))
        # Health and isolation are unchanged even though magnitudes scale.
        self.assertEqual(gained["healthy"], baseline["healthy"])
        self.assertEqual(
            gained["isolation"]["ready"], baseline["isolation"]["ready"]
        )
        self.assertEqual(
            gained["isolation"]["sealed"], baseline["isolation"]["sealed"]
        )
        gained_values = {d["zone_id"]: d["corrected"] for d in gained["deltas"]}
        self.assertEqual(gained_values["A"], "36")
        self.assertEqual(gained_values["D"], None)

    def test_reverse_and_shuffle_order_invariant(self):
        shuffled = list(reversed(self.base))
        self.assertEqual(self._signature(shuffled), self._signature(self.base))

    def test_full_resend_invariant(self):
        self.assertEqual(
            self._signature(self.base + self.base), self._signature(self.base)
        )

    def test_microbatch_slicing_invariant(self):
        replay = PressureReplay()
        checks = replay.batch_invariance(self.complete)
        self.assertTrue(all(item["passed"] for item in checks))
        self.assertTrue(replay.fuzz(20).passed)

    def test_missing_reference_cannot_release(self):
        payload = diagnose(self.base)
        self.assertIn("D", payload["missing_reference"])
        self.assertNotIn("D", payload["isolation"]["ready"])
        self.assertEqual(
            payload["isolation"]["reasons"]["D"], ["missing_reference"]
        )

    def test_same_revision_conflict_is_blocked(self):
        # Same (batch, zone, source) and same revision, different readings.
        rows = self.base + [dict(self.base[0], main_pa="99")]
        payload = diagnose(rows)
        self.assertIn("A", payload["blocked_zones"])
        self.assertIn("A", payload["isolation"]["sealed"])
        self.assertNotIn("A", payload["isolation"]["ready"])

    def test_non_finite_value_rejected(self):
        rows = [dict(self.base[0], main_pa="Infinity")] + self.base[1:]
        payload = diagnose(rows)
        self.assertIn("A", payload["blocked_zones"])

    def test_below_floor_zone_sealed(self):
        rows = [
            dict(self.base[0], main_pa="13", reference_delta_pa="8")
        ] + self.base[1:]
        payload = diagnose(rows)
        self.assertIn("A", payload["isolation"]["sealed"])
        self.assertIn(
            "below_pressure_floor", payload["isolation"]["reasons"]["A"]
        )

    def test_probe_bias_separates_health(self):
        rows = [dict(self.base[0], reference_delta_pa="15")] + self.base[1:]
        payload = diagnose(rows)
        self.assertIn("A", payload["isolation"]["sealed"])
        self.assertIn("probe_bias", payload["isolation"]["reasons"]["A"])

    def test_d_completes_after_reference_supplied(self):
        before = diagnose(self.base)
        after = diagnose(self.complete)
        self.assertIn("D", before["isolation"]["sealed"])
        self.assertEqual(after["isolation"]["ready"], ["A", "B", "C", "D"])
        self.assertTrue(after["isolation"]["complete"])


if __name__ == "__main__":
    unittest.main()
