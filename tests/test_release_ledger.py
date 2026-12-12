from __future__ import annotations
import tempfile,unittest
from decimal import Decimal
from pathlib import Path
from cleanpressure.release_ledger import ReleaseLedger,StaleRelease
from cleanpressure.cleanroom_planner import ReleasePlan,ReleaseAction
def p(rule="v1"):
    return ReleasePlan("p","r12",rule,"zone_scoped",(ReleaseAction("A",Decimal("12")),),(),"zone_scoped")
class TestReleaseLedger(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.path=Path(self.t.name)/"r.sqlite3";self.l=ReleaseLedger(self.path);self.l.register("v1",True)
    def tearDown(self):self.l.close();self.t.cleanup()
    def test_rule(self):self.assertEqual(self.l.active(),"v1")
    def test_open(self):x=p();self.l.save_plan(x);r,c=self.l.open_plan(x);self.assertTrue(c);self.assertEqual(r[0].zone_id,"A")
    def test_replay(self):x=p();self.l.save_plan(x);self.l.open_plan(x);self.assertFalse(self.l.open_plan(x)[1])
    def test_stale(self):
        self.l.register("v0");x=p();self.l.save_plan(x);self.l.activate("v0")
        with self.assertRaises(StaleRelease):self.l.open_plan(x)
    def test_reopen(self):
        x=p();self.l.save_plan(x);self.l.open_plan(x);self.l.close()
        with ReleaseLedger(self.path) as re:self.assertEqual(len(re.accesses("p")),1)
        self.l=ReleaseLedger()
    def test_held(self):
        x=ReleasePlan("h","r12","v1","suite",(),("A","B","C","D"),"held_suite");self.l.save_plan(x)
        with self.assertRaises(Exception):self.l.open_plan(x)
    def test_report(self):
        x=p();self.l.save_plan(x);self.l.open_plan(x);r=self.l.handoff_report();self.assertEqual(r["accesses"],1);self.assertEqual(r["zones"],["A"])
    def test_counts(self):self.assertEqual(self.l.plan_count(),0);self.assertEqual(self.l.access_count(),0)
if __name__=="__main__":unittest.main()
