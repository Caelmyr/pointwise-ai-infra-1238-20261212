from __future__ import annotations
import tempfile,unittest
from decimal import Decimal
from pathlib import Path
from cleanpressure.release_ledger import ReleaseLedger
from cleanpressure.cleanroom_planner import ReleasePlan,ReleaseAction
from cleanpressure.access_gate import AccessGate
def p():return ReleasePlan("p","r12","v1","zone_scoped",(ReleaseAction("A",Decimal("12")),),(),"zone_scoped")
class TestAccessGate(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.l=ReleaseLedger(Path(self.t.name)/"a.sqlite3");self.l.register("v1",True);self.g=AccessGate(self.l)
    def tearDown(self):self.l.close();self.t.cleanup()
    def test_open(self):x=p();self.l.save_plan(x);r=self.g.open("p");self.assertEqual(r.zones,("A",))
    def test_replay(self):x=p();self.l.save_plan(x);self.g.open("p");self.assertTrue(self.g.open("p").replayed)
    def test_read(self):x=p();self.l.save_plan(x);self.g.open("p");self.assertEqual(len(self.g.accesses("p")),1)
    def test_missing(self):
        with self.assertRaises(Exception):self.g.open("missing")
    def test_receipt(self):x=p();self.l.save_plan(x);self.assertFalse(self.g.open("p").replayed)
    def test_zone(self):x=p();self.l.save_plan(x);self.assertIn("A",self.g.open("p").zones)
    def test_report(self):x=p();self.l.save_plan(x);self.g.open("p");self.assertEqual(self.g.report("p")["count"],1)
    def test_status(self):x=p();self.l.save_plan(x);self.g.open("p");self.assertEqual(self.g.status("p"),"open")
if __name__=="__main__":unittest.main()
