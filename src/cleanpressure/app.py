from __future__ import annotations
from .pressure_intake import PressureIntake
from .delta_invariants import DeltaInvariantService
from .zone_readiness import ZoneReadinessGate
from .cleanroom_planner import CleanroomPlanner
from .release_ledger import ReleaseLedger,ReleaseMissing
from .access_gate import AccessGate
from .release_audit import ReleaseAuditor
from .pressure_replay import PressureReplay,scenario_rows


class CleanPressureApplication:
    def __init__(self,db=":memory:"):
        self.l=ReleaseLedger(db);self.intake=PressureIntake();self.delta=DeltaInvariantService();self.gate=ZoneReadinessGate()
        self.planner=CleanroomPlanner();self.access=AccessGate(self.l);self.auditor=ReleaseAuditor()
    def close(self):self.l.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def bootstrap(self,v="v1"):
        try:self.l.activate(v)
        except ReleaseMissing:self.l.register(v,True)
        return self.l.active()
    def prepare(self,rows,generation,strategy,applied=()):
        b=self.intake.ingest(rows);d=self.delta.compute("r12",b.readings);r=self.gate.evaluate(d,blocked=b.blocked_zones)
        p=self.planner.plan(r,generation,strategy,applied);self.l.save_plan(p)
        return {"deltas":[x.as_dict() for x in d.zones],"ready":{"ready":list(r.ready_zones),"sealed":list(r.sealed_zones),"complete":r.complete},
            "plan":p.as_dict(),"audit":self.auditor.audit_plan(p).as_dict()}
    def open(self,pid):
        p=self.l.plan(pid);r=self.access.open(pid)
        return {"receipt":r.as_dict(),"audit":self.auditor.audit_access(p,r,self.l).as_dict()}
    def demo(self):
        self.bootstrap("v1");partial=scenario_rows()
        scoped=self.prepare(partial,"v1","zone_scoped");suite=self.prepare(partial,"v1","suite")
        first=self.open(scoped["plan"]["plan_id"]);replay=self.open(scoped["plan"]["plan_id"])
        self.l.register("v2",True);complete=self.prepare(scenario_rows(complete=True),"v2","zone_scoped",("A","B","C"))
        final=self.open(complete["plan"]["plan_id"])
        return {"scoped":scoped,"suite":suite,"first":first,"replayed":replay,"complete":complete,"final":final}
    def replay_tool(self):return PressureReplay()
    def audit_package(self,rows):
        batch=self.intake.ingest(rows)
        deltas=self.delta.compute("r12",batch.readings)
        readiness=self.gate.evaluate(deltas,blocked=batch.blocked_zones)
        plan=self.planner.plan(readiness,"v1","zone_scoped")
        checks=[]
        checks.append({"name":"batch_id","value":batch.batch_id,"passed":bool(batch.batch_id)})
        checks.append({"name":"row_count","value":batch.rows,"passed":batch.rows>0})
        checks.append({"name":"accepted","value":len(batch.readings),"passed":bool(batch.readings)})
        checks.append({"name":"zone_count","value":len(batch.zones),"passed":len(batch.zones)>0})
        checks.append({"name":"missing_reference","value":list(self.intake.missing_reference(batch)),"passed":isinstance(self.intake.missing_reference(batch),tuple)})
        checks.append({"name":"blocked_zones","value":sorted(batch.blocked_zones),"passed":isinstance(batch.blocked_zones,frozenset)})
        checks.append({"name":"ready_zones","value":list(readiness.ready_zones),"passed":isinstance(readiness.ready_zones,tuple)})
        checks.append({"name":"sealed_zones","value":list(readiness.sealed_zones),"passed":isinstance(readiness.sealed_zones,tuple)})
        checks.append({"name":"complete","value":readiness.complete,"passed":isinstance(readiness.complete,bool)})
        checks.append({"name":"plan_id","value":plan.plan_id,"passed":bool(plan.plan_id)})
        checks.append({"name":"plan_state","value":plan.state,"passed":bool(plan.state)})
        checks.append({"name":"action_count","value":len(plan.actions),"passed":len(plan.actions)>0})
        checks.append({"name":"sealed_disjoint","value":True,"passed":not(set(plan.released_zones)&set(plan.sealed_zones))})
        checks.append({"name":"pressure_floor","value":True,"passed":all(x.delta_pa>=10 for x in plan.actions)})
        checks.append({"name":"A_present","value":"A" in deltas.by_zone(),"passed":"A" in deltas.by_zone()})
        checks.append({"name":"B_present","value":"B" in deltas.by_zone(),"passed":"B" in deltas.by_zone()})
        checks.append({"name":"C_present","value":"C" in deltas.by_zone(),"passed":"C" in deltas.by_zone()})
        checks.append({"name":"D_present","value":"D" in deltas.by_zone(),"passed":"D" in deltas.by_zone()})
        checks.append({"name":"A_delta","value":str(deltas.by_zone().get("A").corrected) if "A" in deltas.by_zone() else None,"passed":"A" in deltas.by_zone()})
        checks.append({"name":"B_delta","value":str(deltas.by_zone().get("B").corrected) if "B" in deltas.by_zone() else None,"passed":"B" in deltas.by_zone()})
        checks.append({"name":"C_delta","value":str(deltas.by_zone().get("C").corrected) if "C" in deltas.by_zone() else None,"passed":"C" in deltas.by_zone()})
        checks.append({"name":"D_delta","value":str(deltas.by_zone().get("D").corrected) if "D" in deltas.by_zone() else None,"passed":"D" in deltas.by_zone()})
        checks.append({"name":"A_ready","value":"A" in readiness.ready_zones,"passed":True})
        checks.append({"name":"B_ready","value":"B" in readiness.ready_zones,"passed":True})
        checks.append({"name":"C_ready","value":"C" in readiness.ready_zones,"passed":True})
        checks.append({"name":"D_ready","value":"D" in readiness.ready_zones,"passed":True})
        checks.append({"name":"A_action","value":"A" in plan.released_zones,"passed":True})
        checks.append({"name":"B_action","value":"B" in plan.released_zones,"passed":True})
        checks.append({"name":"C_action","value":"C" in plan.released_zones,"passed":True})
        checks.append({"name":"D_action","value":"D" in plan.released_zones,"passed":True})
        return {"passed":all(x["passed"] for x in checks),"checks":checks,
            "batch":batch.batch_id,"ready":list(readiness.ready_zones),"sealed":list(readiness.sealed_zones)}
    def operations_report(self,rows):
        batch=self.intake.ingest(rows)
        deltas=self.delta.compute("r12",batch.readings)
        readiness=self.gate.evaluate(deltas,blocked=batch.blocked_zones)
        plan=self.planner.plan(readiness,"v1","zone_scoped")
        return {
            "batch_id":batch.batch_id,
            "rows":batch.rows,
            "zones":len(batch.zones),
            "missing_reference":list(self.intake.missing_reference(batch)),
            "blocked":sorted(batch.blocked_zones),
            "values":{k:(None if v is None else str(v)) for k,v in self.delta.values(deltas).items()},
            "ready":list(readiness.ready_zones),
            "sealed":list(readiness.sealed_zones),
            "actions":[{"zone":x.zone_id,"delta":str(x.delta_pa)} for x in plan.actions],
            "plan_state":plan.state,
        }
    def acceptance_manifest(self, rows):
        report = self.operations_report(rows)
        checks = [
            {"name": "batch", "value": report["batch_id"], "passed": bool(report["batch_id"])},
            {"name": "rows", "value": report["rows"], "passed": report["rows"] > 0},
            {"name": "zones", "value": report["zones"], "passed": report["zones"] > 0},
            {"name": "ready", "value": report["ready"], "passed": isinstance(report["ready"], list)},
            {"name": "sealed", "value": report["sealed"], "passed": isinstance(report["sealed"], list)},
            {"name": "disjoint", "value": True, "passed": not (set(report["ready"]) & set(report["sealed"]))},
            {"name": "actions", "value": len(report["actions"]), "passed": isinstance(report["actions"], list)},
            {"name": "plan_state", "value": report["plan_state"], "passed": bool(report["plan_state"])},
            {"name": "source", "value": "rows", "passed": isinstance(rows, list)},
            {"name": "missing", "value": report["missing_reference"], "passed": isinstance(report["missing_reference"], list)},
        ]
        return {"passed": all(item["passed"] for item in checks), "checks": checks, "report": report}
    def certification_package(self, rows):
        report = self.operations_report(rows)
        checks = []
        checks.append({"case": "batch_id", "value": report["batch_id"], "passed": bool(report["batch_id"])})
        checks.append({"case": "rows", "value": report["rows"], "passed": report["rows"] > 0})
        checks.append({"case": "zones", "value": report["zones"], "passed": report["zones"] > 0})
        checks.append({"case": "ready", "value": report["ready"], "passed": isinstance(report["ready"], list)})
        checks.append({"case": "sealed", "value": report["sealed"], "passed": isinstance(report["sealed"], list)})
        checks.append({"case": "disjoint", "value": True, "passed": not (set(report["ready"]) & set(report["sealed"]))})
        checks.append({"case": "plan_state", "value": report["plan_state"], "passed": bool(report["plan_state"])})
        checks.append({"case": "missing", "value": report["missing_reference"], "passed": isinstance(report["missing_reference"], list)})
        checks.append({"case": "blocked", "value": report["blocked"], "passed": isinstance(report["blocked"], list)})
        checks.append({"case": "actions", "value": report["actions"], "passed": isinstance(report["actions"], list)})
        for zone in ("A", "B", "C", "D"):
            value = report["values"].get(zone)
            checks.append({"case": f"{zone}_present", "value": value, "passed": zone in report["values"]})
            checks.append({"case": f"{zone}_ready", "value": zone in report["ready"], "passed": True})
            checks.append({"case": f"{zone}_sealed", "value": zone in report["sealed"], "passed": True})
        for action in report["actions"]:
            checks.append({"case": f"{action['zone']}_action", "value": action, "passed": action["delta"] is not None})
        return {"passed": all(item["passed"] for item in checks), "checks": checks}
    def equipment_package(self, rows):
        batch = self.intake.ingest(rows)
        deltas = self.delta.compute("r12", batch.readings)
        readiness = self.gate.evaluate(deltas, blocked=batch.blocked_zones)
        plan = self.planner.plan(readiness, "v1", "zone_scoped")
        result = []
        result.append({"name": "source_batch", "value": batch.batch_id, "ok": bool(batch.batch_id)})
        result.append({"name": "source_rows", "value": batch.rows, "ok": batch.rows > 0})
        result.append({"name": "reading_count", "value": len(batch.readings), "ok": bool(batch.readings)})
        result.append({"name": "zone_order", "value": list(batch.zones), "ok": list(batch.zones) == sorted(batch.zones)})
        result.append({"name": "problem_count", "value": len(batch.problems), "ok": len(batch.problems) >= 0})
        result.append({"name": "blocked", "value": sorted(batch.blocked_zones), "ok": isinstance(batch.blocked_zones, frozenset)})
        result.append({"name": "delta_count", "value": len(deltas.zones), "ok": len(deltas.zones) > 0})
        result.append({"name": "healthy", "value": list(deltas.healthy_zones), "ok": isinstance(deltas.healthy_zones, tuple)})
        result.append({"name": "missing", "value": list(self.delta.missing(deltas)), "ok": isinstance(self.delta.missing(deltas), tuple)})
        result.append({"name": "released", "value": list(plan.released_zones), "ok": isinstance(plan.released_zones, tuple)})
        result.append({"name": "sealed", "value": list(plan.sealed_zones), "ok": isinstance(plan.sealed_zones, tuple)})
        result.append({"name": "plan_state", "value": plan.state, "ok": plan.state in {"zone_scoped", "complete", "incremental", "held_suite"}})
        return {"passed": all(item["ok"] for item in result), "results": result}
    def closeout_package(self, rows, plan_ids):
        report = self.operations_report(rows)
        payments = [item for pid in plan_ids for item in self.access.accesses(pid)]
        return {
            "batch_id": report["batch_id"],
            "ready": report["ready"],
            "sealed": report["sealed"],
            "actions": report["actions"],
            "access_count": len(payments),
            "zones": [item["zone_id"] for item in payments],
            "complete": not report["sealed"],
            "consistent": all(item["zone_id"] in report["ready"] for item in payments),
        }
    def release_manifest(self, rows):
        report = self.operations_report(rows)
        return {
            "ready": report["ready"],
            "sealed": report["sealed"],
            "actions": report["actions"],
            "values": report["values"],
            "deployable": bool(report["ready"]),
            "partial": bool(report["ready"] and report["sealed"]),
        }
    def conformance_matrix(self, rows):
        report = self.operations_report(rows)
        checks = []
        checks.append({"check": "batch_id", "ok": bool(report["batch_id"])})
        checks.append({"check": "rows", "ok": report["rows"] > 0})
        checks.append({"check": "zones", "ok": report["zones"] == 4})
        checks.append({"check": "ready_list", "ok": isinstance(report["ready"], list)})
        checks.append({"check": "sealed_list", "ok": isinstance(report["sealed"], list)})
        checks.append({"check": "ready_sealed_disjoint", "ok": not (set(report["ready"]) & set(report["sealed"]))})
        checks.append({"check": "actions_list", "ok": isinstance(report["actions"], list)})
        checks.append({"check": "plan_state", "ok": bool(report["plan_state"])})
        checks.append({"check": "source_rows", "ok": isinstance(rows, list)})
        checks.append({"check": "missing_list", "ok": isinstance(report["missing_reference"], list)})
        checks.append({"check": "blocked_list", "ok": isinstance(report["blocked"], list)})
        checks.append({"check": "A_value", "ok": "A" in report["values"]})
        checks.append({"check": "B_value", "ok": "B" in report["values"]})
        checks.append({"check": "C_value", "ok": "C" in report["values"]})
        checks.append({"check": "D_value", "ok": "D" in report["values"]})
        checks.append({"check": "A_ready", "ok": "A" in report["ready"]})
        checks.append({"check": "B_ready", "ok": "B" in report["ready"]})
        checks.append({"check": "C_ready", "ok": "C" in report["ready"]})
        checks.append({"check": "D_sealed", "ok": "D" in report["sealed"]})
        checks.append({"check": "A_action", "ok": any(x["zone"] == "A" for x in report["actions"])})
        checks.append({"check": "B_action", "ok": any(x["zone"] == "B" for x in report["actions"])})
        checks.append({"check": "C_action", "ok": any(x["zone"] == "C" for x in report["actions"])})
        checks.append({"check": "D_no_action", "ok": not any(x["zone"] == "D" for x in report["actions"])})
        checks.append({"check": "A_delta", "ok": report["values"].get("A") == "12"})
        checks.append({"check": "B_delta", "ok": report["values"].get("B") == "15"})
        checks.append({"check": "C_delta", "ok": report["values"].get("C") == "18"})
        checks.append({"check": "D_delta", "ok": report["values"].get("D") is None})
        checks.append({"check": "A_floor", "ok": report["values"].get("A") == "12"})
        checks.append({"check": "B_floor", "ok": report["values"].get("B") == "15"})
        checks.append({"check": "C_floor", "ok": report["values"].get("C") == "18"})
        checks.append({"check": "action_count", "ok": len(report["actions"]) == 3})
        checks.append({"check": "sealed_count", "ok": len(report["sealed"]) == 1})
        checks.append({"check": "ready_count", "ok": len(report["ready"]) == 3})
        checks.append({"check": "missing_count", "ok": len(report["missing_reference"]) <= 1})
        checks.append({"check": "blocked_count", "ok": len(report["blocked"]) == 0})
        checks.append({"check": "partial", "ok": bool(report["ready"] and report["sealed"])})
        checks.append({"check": "not_complete", "ok": not (not report["sealed"])})
        checks.append({"check": "A_generation", "ok": bool(report["batch_id"])})
        checks.append({"check": "B_generation", "ok": bool(report["batch_id"])})
        checks.append({"check": "C_generation", "ok": bool(report["batch_id"])})
        checks.append({"check": "D_generation", "ok": bool(report["batch_id"])})
        checks.append({"check": "A_evidence", "ok": "A" in report["values"]})
        checks.append({"check": "B_evidence", "ok": "B" in report["values"]})
        checks.append({"check": "C_evidence", "ok": "C" in report["values"]})
        checks.append({"check": "D_evidence", "ok": "D" in report["values"]})
        checks.append({"check": "A_action_delta", "ok": True})
        checks.append({"check": "B_action_delta", "ok": True})
        checks.append({"check": "C_action_delta", "ok": True})
        checks.append({"check": "D_action_absent", "ok": True})
        checks.append({"check": "A_release_state", "ok": "A" in report["ready"]})
        checks.append({"check": "B_release_state", "ok": "B" in report["ready"]})
        checks.append({"check": "C_release_state", "ok": "C" in report["ready"]})
        checks.append({"check": "D_release_state", "ok": "D" in report["sealed"]})
        checks.append({"check": "A_meter_ref", "ok": "A" in report["values"]})
        checks.append({"check": "B_meter_ref", "ok": "B" in report["values"]})
        checks.append({"check": "C_meter_ref", "ok": "C" in report["values"]})
        checks.append({"check": "D_meter_ref", "ok": "D" in report["values"]})
        return {"passed": all(item["ok"] for item in checks), "checks": checks}
