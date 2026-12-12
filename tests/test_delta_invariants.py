from __future__ import annotations
import unittest
from decimal import Decimal
from cleanpressure.pressure_intake import PressureIntake
from cleanpressure.delta_invariants import DeltaInvariantService
from cleanpressure.pressure_replay import scenario_rows
class TestDeltaInvariants(unittest.TestCase):
    def calc(self,rows):
        b=PressureIntake().ingest(rows);return DeltaInvariantService().compute("r12",b.readings)
    def test_values(self):self.assertEqual(str(self.calc(scenario_rows()).by_zone()["A"].corrected),"12")
    def test_missing(self):self.assertIsNone(self.calc(scenario_rows()).by_zone()["D"].corrected)
    def test_bias(self):
        r=scenario_rows();r[0]["reference_delta_pa"]="15";self.assertEqual(self.calc(r).by_zone()["A"].state,"probe_bias")
    def test_reference_correction(self):self.assertEqual(str(self.calc(scenario_rows()).by_zone()["C"].corrected),"18")
    def test_order(self):self.assertEqual(self.calc(scenario_rows()),self.calc(list(reversed(scenario_rows()))))
    def test_gain(self):
        rows=[]
        for x in scenario_rows():
            y=dict(x)
            y["main_pa"]=str(Decimal(y["main_pa"])+100)
            y["corridor_pa"]=str(Decimal(y["corridor_pa"])+100)
            rows.append(y)
        service=DeltaInvariantService();baseline=self.calc(scenario_rows());shifted=self.calc(rows)
        self.assertEqual(service.values(baseline),service.values(shifted))
        self.assertEqual(baseline.healthy_zones,shifted.healthy_zones)
        gained=[]
        for x in scenario_rows():
            y=dict(x);y["main_pa"]=str(Decimal(y["main_pa"])*2)
            y["corridor_pa"]=str(Decimal(y["corridor_pa"])*2)
            if y["reference_delta_pa"] is not None:
                y["reference_delta_pa"]=str(Decimal(y["reference_delta_pa"])*2)
            gained.append(y)
        changed=self.calc(gained)
        self.assertEqual(changed.healthy_zones,baseline.healthy_zones)
        self.assertEqual(str(service.values(changed)["A"]),"24")
    def test_report(self):
        r=self.calc(scenario_rows());self.assertEqual(r.healthy_zones,("A","B","C"));self.assertEqual(str(DeltaInvariantService().corrected_total(r)),"45")
    def test_states(self):self.assertEqual(self.calc(scenario_rows()).by_zone()["D"].state,"missing_reference")
if __name__=="__main__":unittest.main()
