from __future__ import annotations
import tempfile,unittest
from decimal import Decimal
from pathlib import Path
from cleanpressure.release_audit import ReleaseAuditor
from cleanpressure.cleanroom_planner import ReleasePlan,ReleaseAction
from cleanpressure.release_ledger import ReleaseLedger
from cleanpressure.access_gate import AccessGate
def p():return ReleasePlan("p","r12","v1","zone_scoped",(ReleaseAction("A",Decimal("12")),),("D",),"zone_scoped")
class TestReleaseAudit(unittest.TestCase):
    def setUp(self):self.a=ReleaseAuditor()
    def test_plan(self):self.assertTrue(self.a.audit_plan(p()).passed)
    def test_access(self):
        with tempfile.TemporaryDirectory() as d:
            with ReleaseLedger(Path(d)/"x.sqlite3") as l:
                l.register("v1",True);x=p();l.save_plan(x);r=AccessGate(l).open("p");self.assertTrue(self.a.audit_access(x,r,l).passed)
    def test_bad(self):
        x=ReleasePlan("x","r12","v1","zone_scoped",(ReleaseAction("A",Decimal("8")),),(),"zone_scoped");self.assertFalse(self.a.audit_plan(x).passed)
    def test_held(self):self.assertTrue(self.a.audit_plan(ReleasePlan("h","r12","v1","suite",(),("A","B","C","D"),"held_suite")).passed)
    def test_subject(self):self.assertEqual(self.a.audit_plan(p()).subject_id,"p")
    def test_dict(self):self.assertIn("passed",self.a.audit_plan(p()).as_dict())
    def test_report(self):
        with tempfile.TemporaryDirectory() as d:
            with ReleaseLedger(Path(d)/"x.sqlite3") as l:
                l.register("v1",True);x=p();l.save_plan(x);AccessGate(l).open("p");self.assertTrue(self.a.handoff_report(x,l)["status"]=="pass")
    def test_lines(self):self.assertTrue(self.a.audit_plan(p()).passed)
if __name__=="__main__":unittest.main()
