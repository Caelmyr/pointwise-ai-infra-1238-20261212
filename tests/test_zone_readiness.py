from __future__ import annotations
import unittest
from decimal import Decimal
from cleanpressure.pressure_intake import PressureIntake
from cleanpressure.delta_invariants import DeltaInvariantService
from cleanpressure.zone_readiness import ZoneReadinessGate
from cleanpressure.pressure_replay import scenario_rows
class TestZoneReadiness(unittest.TestCase):
    def report(self,rows,blocked=frozenset()):
        b=PressureIntake().ingest(rows);d=DeltaInvariantService().compute("r12",b.readings)
        return ZoneReadinessGate().evaluate(d,Decimal("10"),blocked)
    def test_partial(self):self.assertEqual(self.report(scenario_rows()).sealed_zones,("D",))
    def test_complete(self):self.assertTrue(self.report(scenario_rows(complete=True)).complete)
    def test_conflict(self):self.assertIn("A",self.report(scenario_rows(complete=True),frozenset({"A"})).sealed_zones)
    def test_low(self):
        r=scenario_rows();r[0]["reference_delta_pa"]="8";r[0]["main_pa"]="13";self.assertIn("A",self.report(r).sealed_zones)
    def test_ready(self):self.assertEqual(self.report(scenario_rows()).ready_zones,("A","B","C"))
    def test_empty(self):self.assertFalse(self.report([]).complete)
    def test_report(self):
        r=self.report(scenario_rows());g=ZoneReadinessGate();self.assertEqual(g.ready_count(r),3);self.assertEqual(g.sealed_count(r),1)
    def test_lines(self):self.assertIn("C",self.report(scenario_rows()).ready_zones)
if __name__=="__main__":unittest.main()
