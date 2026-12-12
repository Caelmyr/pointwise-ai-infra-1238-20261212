from __future__ import annotations
import unittest
from cleanpressure.pressure_intake import PressureIntake
def row(**c):
    d={"batch_id":"r12","zone_id":"A","main_pa":"17","corridor_pa":"5","reference_delta_pa":"12","revision":1,"source":"sensor"};d.update(c);return d
class TestPressureIntake(unittest.TestCase):
    def setUp(self):self.i=PressureIntake()
    def test_delta(self):self.assertEqual(self.i.ingest([row()]).readings[0].primary_delta,12)
    def test_missing(self):self.assertIsNone(self.i.ingest([row(reference_delta_pa=None)]).readings[0].reference_delta_pa)
    def test_conflict(self):self.assertIn("A",self.i.ingest([row(),row(main_pa="18")]).blocked_zones)
    def test_duplicate(self):self.assertEqual(len(self.i.ingest([row(),row()]).readings),1)
    def test_nonfinite(self):self.assertIn("A",self.i.ingest([row(main_pa="Infinity")]).blocked_zones)
    def test_negative_allowed(self):self.assertEqual(str(self.i.ingest([row(main_pa="-2",reference_delta_pa="-7")]).readings[0].primary_delta),"-7")
    def test_report(self):
        b=self.i.ingest([row()]);r=self.i.validation_report(b);self.assertEqual(r["zone_count"],1);self.assertEqual(r["zones"]["A"]["primary_delta"],"12")
    def test_lines(self):b=self.i.ingest([row()]);self.assertEqual(self.i.summary_lines(b),("A:12",));self.assertTrue(self.i.complete(b))
if __name__=="__main__":unittest.main()
