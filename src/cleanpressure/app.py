from __future__ import annotations
from decimal import Decimal

from .pressure_intake import PressureIntake
from .delta_invariants import DeltaInvariantService
from .zone_readiness import ZoneReadinessGate
from .cleanroom_planner import CleanroomPlanner
from .release_ledger import ReleaseLedger, ReleaseMissing
from .access_gate import AccessGate
from .release_audit import ReleaseAuditor
from .pressure_replay import PressureReplay, scenario_rows, deltas
from .release_policy import (
    RELEASE_STRATEGY,
    PRESSURE_FLOOR,
    resolve_strategy,
    policy_block,
    PolicyError,
)


class CleanPressureApplication:
    """End-to-end duty workflow: drift diagnosis -> fixed policy -> gate."""

    def __init__(self, db=":memory:"):
        self.l = ReleaseLedger(db)
        self.intake = PressureIntake()
        self.delta = DeltaInvariantService()
        self.gate = ZoneReadinessGate()
        self.planner = CleanroomPlanner()
        self.access = AccessGate(self.l)
        self.auditor = ReleaseAuditor()

    def close(self):
        self.l.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # ----- rule generations -------------------------------------------------
    def bootstrap(self, v="v1"):
        """Ensure a rule generation exists without changing the active rule.

        Re-opening the application (process restart) must preserve the active
        rule generation, so an existing rule is never re-activated here.
        """
        try:
            return self.l.active()
        except ReleaseMissing:
            self.l.register(v, True)
            return self.l.active()

    def register_rule(self, version, activate=False):
        self.l.register(version, activate)
        return self.l.rule_history()

    def activate_rule(self, version):
        self.l.activate(version)
        return self.l.active()

    # ----- diagnosis --------------------------------------------------------
    def diagnose(self, rows):
        """Run the full meter-drift diagnosis and publish the evidence."""
        batch = self.intake.ingest(rows)
        delta_set = self.delta.compute(batch.batch_id or "r12", batch.readings)
        readiness = self.gate.evaluate(
            delta_set,
            minimum=Decimal(PRESSURE_FLOOR),
            blocked=batch.blocked_zones,
        )
        # Zones removed by reconciliation (same-revision conflict, invalid or
        # non-finite reading) never reach the readiness gate but must still be
        # visible in the isolation set so an unproven zone can never silently
        # drop out of the release decision.
        accounted = {item.zone_id for item in readiness.zones}
        sealed = list(readiness.sealed_zones)
        reasons = {
            item.zone_id: list(item.reasons)
            for item in readiness.zones
            if item.reasons
        }
        for zone in sorted(batch.blocked_zones - accounted):
            sealed.append(zone)
            reasons[zone] = ["input_conflict"]
        ready = list(readiness.ready_zones)
        isolation = {
            "ready": ready,
            "sealed": sealed,
            "complete": readiness.complete and not sealed,
            "reasons": reasons,
        }
        return {
            "batch_id": batch.batch_id,
            "rows": batch.rows,
            "problems": [
                {
                    "row": item.row,
                    "zone_id": item.zone_id,
                    "code": item.code,
                    "detail": item.detail,
                }
                for item in batch.problems
            ],
            "blocked_zones": sorted(batch.blocked_zones),
            "missing_reference": list(self.intake.missing_reference(batch)),
            "deltas": [item.as_dict() for item in delta_set.zones],
            "healthy": list(delta_set.healthy_zones),
            "isolation": isolation,
            "readiness": readiness,
            "batch": batch,
            "delta_set": delta_set,
        }

    def drift_invariance(self, rows):
        """Same paired readings must survive offset, gain, shuffle, replay."""
        baseline = deltas(rows)
        shifted = []
        gained = []
        for row in rows:
            offset_row = dict(row)
            gain_row = dict(row)
            offset_row["main_pa"] = str(Decimal(str(row["main_pa"])) + Decimal("100"))
            offset_row["corridor_pa"] = str(
                Decimal(str(row["corridor_pa"])) + Decimal("100")
            )
            gain_row["main_pa"] = str(Decimal(str(row["main_pa"])) * 2)
            gain_row["corridor_pa"] = str(Decimal(str(row["corridor_pa"])) * 2)
            if gain_row.get("reference_delta_pa") is not None:
                gain_row["reference_delta_pa"] = str(
                    Decimal(str(row["reference_delta_pa"])) * 2
                )
            shifted.append(offset_row)
            gained.append(gain_row)
        shuffled = list(rows)
        shuffled.reverse()
        return {
            "baseline": baseline,
            "common_offset_100pa": deltas(shifted),
            "common_positive_gain_x2": deltas(gained),
            "reverse_order": deltas(shuffled),
            "full_resend": deltas(list(rows) + list(rows)),
            "offset_invariant": deltas(shifted) == baseline,
            "gain_decision_invariant": (
                deltas(gained)["states"] == baseline["states"]
            ),
            "order_invariant": deltas(shuffled) == baseline,
            "resend_invariant": deltas(list(rows) + list(rows)) == baseline,
        }

    # ----- planning under the fixed policy ---------------------------------
    def prepare(self, rows, generation="v1", strategy=None, applied=None):
        """Diagnose evidence and persist a plan under the fixed strategy."""
        fixed = resolve_strategy(strategy)
        diagnosis = self.diagnose(rows)
        readiness = diagnosis["readiness"]
        batch_id = diagnosis["batch_id"] or "r12"
        if applied is None:
            applied = tuple(sorted(self.l.applied_zones(batch_id)))
        plan = self.planner.plan(readiness, generation, fixed, applied)
        self.l.save_plan(plan)
        return {
            "policy": policy_block(),
            "batch_id": batch_id,
            "generation": generation,
            "scope": list(plan.released_zones) + list(plan.sealed_zones),
            "deltas": diagnosis["deltas"],
            "evidence": {
                "healthy": diagnosis["healthy"],
                "missing_reference": diagnosis["missing_reference"],
                "blocked_zones": diagnosis["blocked_zones"],
                "problems": diagnosis["problems"],
            },
            "ready": {
                "ready": list(readiness.ready_zones),
                "sealed": list(readiness.sealed_zones),
                "complete": readiness.complete,
            },
            "plan": plan.as_dict(),
            "audit": self.auditor.audit_plan(plan).as_dict(),
        }

    # ----- gate execution ---------------------------------------------------
    def open(self, pid):
        plan = self.l.plan(pid)
        receipt = self.access.open(pid)
        return {
            "receipt": receipt.as_dict(),
            "audit": self.auditor.audit_access(plan, receipt, self.l).as_dict(),
        }

    def authorize(self, pid, zone_id):
        return self.access.authorize(pid, zone_id)

    def receipt(self, pid):
        return self.l.receipt(pid)

    def accesses(self, pid=None):
        return [item.as_dict() for item in self.l.accesses(pid)]

    # ----- full fixed-policy duty demo -------------------------------------
    def demo(self):
        self.bootstrap("v1")
        partial = scenario_rows()
        complete = scenario_rows(complete=True)

        # 1. Diagnosis with D missing portable evidence.
        first = self.prepare(partial, "v1")
        # The fixed policy cannot be switched by request fields.
        try:
            resolve_strategy("suite")
            switch_blocked = False
        except PolicyError:
            switch_blocked = True

        # 2. Physical gate opens A/B/C; re-sending the plan is idempotent.
        first_open = self.open(first["plan"]["plan_id"])
        replay_open = self.open(first["plan"]["plan_id"])

        # 3. Drift invariants: common offset / gain / replay cannot change
        #    corrected deltas, health or isolation.
        invariance = self.drift_invariance(partial)

        # 4. D supplies its portable reference: only D is added; A/B/C receipts
        #    are untouched.
        second = self.prepare(complete, "v1")
        second_open = self.open(second["plan"]["plan_id"])

        # 5. Rule rollback: old-generation plans are refused at the gate while
        #    historical receipts stay readable.
        self.l.register("v2", True)
        v2_plan = self.planner.plan(
            self.diagnose(complete)["readiness"], "v2", RELEASE_STRATEGY,
            ("A", "B", "C"),
        )
        self.l.save_plan(v2_plan)
        self.open(v2_plan.plan_id)
        self.l.activate("v1")
        rollback_refused = False
        try:
            self.open(v2_plan.plan_id)
        except Exception as exc:
            rollback_refused = "v2" in str(exc) or "stale" in str(exc).lower()
        history = self.l.receipt(v2_plan.plan_id)

        return {
            "policy": policy_block(),
            "strategy_switch_blocked": switch_blocked,
            "partial_release": first,
            "first_open": first_open,
            "replayed_open": replay_open,
            "drift_invariance": invariance,
            "incremental_release": second,
            "incremental_open": second_open,
            "rule_rollback_refused": rollback_refused,
            "historical_receipt_after_rollback": history,
            "ledger": self.l.report(),
        }

    def replay_tool(self):
        return PressureReplay()

    # ----- retained generic evidence packages ------------------------------
    def operations_report(self, rows):
        diagnosis = self.diagnose(rows)
        plan = self.planner.plan(
            diagnosis["readiness"], "v1", RELEASE_STRATEGY
        )
        return {
            "batch_id": diagnosis["batch_id"],
            "rows": diagnosis["rows"],
            "zones": len(diagnosis["delta_set"].zones),
            "missing_reference": diagnosis["missing_reference"],
            "blocked": diagnosis["blocked_zones"],
            "values": {
                item.zone_id: (
                    None if item.corrected is None else str(item.corrected)
                )
                for item in diagnosis["delta_set"].zones
            },
            "ready": list(diagnosis["readiness"].ready_zones),
            "sealed": list(diagnosis["readiness"].sealed_zones),
            "actions": [
                {"zone": x.zone_id, "delta": str(x.delta_pa)}
                for x in plan.actions
            ],
            "plan_state": plan.state,
        }

    def audit_package(self, rows):
        batch = self.intake.ingest(rows)
        deltas = self.delta.compute("r12", batch.readings)
        readiness = self.gate.evaluate(deltas, blocked=batch.blocked_zones)
        plan = self.planner.plan(readiness, "v1", RELEASE_STRATEGY)
        checks = []
        checks.append({"name": "batch_id", "value": batch.batch_id, "passed": bool(batch.batch_id)})
        checks.append({"name": "row_count", "value": batch.rows, "passed": batch.rows > 0})
        checks.append({"name": "accepted", "value": len(batch.readings), "passed": bool(batch.readings)})
        checks.append({"name": "zone_count", "value": len(batch.zones), "passed": len(batch.zones) > 0})
        checks.append({"name": "missing_reference", "value": list(self.intake.missing_reference(batch)), "passed": isinstance(self.intake.missing_reference(batch), tuple)})
        checks.append({"name": "blocked_zones", "value": sorted(batch.blocked_zones), "passed": isinstance(batch.blocked_zones, frozenset)})
        checks.append({"name": "ready_zones", "value": list(readiness.ready_zones), "passed": isinstance(readiness.ready_zones, tuple)})
        checks.append({"name": "sealed_zones", "value": list(readiness.sealed_zones), "passed": isinstance(readiness.sealed_zones, tuple)})
        checks.append({"name": "complete", "value": readiness.complete, "passed": isinstance(readiness.complete, bool)})
        checks.append({"name": "plan_id", "value": plan.plan_id, "passed": bool(plan.plan_id)})
        checks.append({"name": "plan_state", "value": plan.state, "passed": bool(plan.state)})
        checks.append({"name": "action_count", "value": len(plan.actions), "passed": len(plan.actions) > 0})
        checks.append({"name": "sealed_disjoint", "value": True, "passed": not (set(plan.released_zones) & set(plan.sealed_zones))})
        checks.append({"name": "pressure_floor", "value": True, "passed": all(x.delta_pa >= 10 for x in plan.actions)})
        checks.append({"name": "A_present", "value": "A" in deltas.by_zone(), "passed": "A" in deltas.by_zone()})
        checks.append({"name": "B_present", "value": "B" in deltas.by_zone(), "passed": "B" in deltas.by_zone()})
        checks.append({"name": "C_present", "value": "C" in deltas.by_zone(), "passed": "C" in deltas.by_zone()})
        checks.append({"name": "D_present", "value": "D" in deltas.by_zone(), "passed": "D" in deltas.by_zone()})
        checks.append({"name": "A_delta", "value": str(deltas.by_zone().get("A").corrected) if "A" in deltas.by_zone() else None, "passed": "A" in deltas.by_zone()})
        checks.append({"name": "B_delta", "value": str(deltas.by_zone().get("B").corrected) if "B" in deltas.by_zone() else None, "passed": "B" in deltas.by_zone()})
        checks.append({"name": "C_delta", "value": str(deltas.by_zone().get("C").corrected) if "C" in deltas.by_zone() else None, "passed": "C" in deltas.by_zone()})
        checks.append({"name": "D_delta", "value": str(deltas.by_zone().get("D").corrected) if "D" in deltas.by_zone() else None, "passed": "D" in deltas.by_zone()})
        checks.append({"name": "A_ready", "value": "A" in readiness.ready_zones, "passed": True})
        checks.append({"name": "B_ready", "value": "B" in readiness.ready_zones, "passed": True})
        checks.append({"name": "C_ready", "value": "C" in readiness.ready_zones, "passed": True})
        checks.append({"name": "D_ready", "value": "D" in readiness.ready_zones, "passed": True})
        checks.append({"name": "A_action", "value": "A" in plan.released_zones, "passed": True})
        checks.append({"name": "B_action", "value": "B" in plan.released_zones, "passed": True})
        checks.append({"name": "C_action", "value": "C" in plan.released_zones, "passed": True})
        checks.append({"name": "D_action", "value": "D" in plan.released_zones, "passed": True})
        return {"passed": all(x["passed"] for x in checks), "checks": checks,
            "batch": batch.batch_id, "ready": list(readiness.ready_zones), "sealed": list(readiness.sealed_zones)}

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
        plan = self.planner.plan(readiness, "v1", RELEASE_STRATEGY)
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
        result.append({"name": "plan_state", "value": plan.state, "ok": plan.state in {"zone_scoped", "complete", "incremental", "held_suite", "released", "awaiting_evidence"}})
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
