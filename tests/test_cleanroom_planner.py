from __future__ import annotations
import unittest
from decimal import Decimal
from cleanpressure.zone_readiness import ReadinessReport,ZoneState
from cleanpressure.cleanroom_planner import CleanroomPlanner
def rep(full=False):
    zones=tuple(ZoneState(z,full or z!="D",Decimal("12") if z!="D" else (Decimal("10") if full else None),(() if full or z!="D" else ("missing",))) for z in ("A","B","C","D"))
    return ReadinessReport("r12",zones)
class TestCleanroomPlanner(unittest.TestCase):
    def setUp(self):self.p=CleanroomPlanner()
    def test_scoped(self):self.assertEqual(tuple(x.zone_id for x in self.p.plan(rep(),"v1","zone_scoped").actions),("A","B","C"))
    def test_suite(self):self.assertEqual(self.p.plan(rep(),"v1","suite").actions,())
    def test_complete(self):self.assertEqual(len(self.p.plan(rep(True),"v1","suite").actions),4)
    def test_incremental(self):self.assertEqual(tuple(x.zone_id for x in self.p.plan(rep(True),"v1","zone_scoped",("A","B","C")).actions),("D",))
    def test_ids(self):self.assertNotEqual(self.p.plan(rep(),"v1","zone_scoped").plan_id,self.p.plan(rep(),"v1","suite").plan_id)
    def test_invalid(self):
        with self.assertRaises(ValueError):self.p.plan(rep(),"v1","auto")
    def test_report(self):
        p=self.p.plan(rep(),"v1","zone_scoped");self.assertEqual(self.p.released_count(p),3);self.assertEqual(self.p.held_count(p),1)
    def test_actions(self):self.assertEqual(self.p.plan(rep(),"v1","zone_scoped").zone_map()["A"],"open_clean_zone")
if __name__=="__main__":unittest.main()
