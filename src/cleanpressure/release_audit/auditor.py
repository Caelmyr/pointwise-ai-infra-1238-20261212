from __future__ import annotations

from cleanpressure.access_gate import GateReceipt
from cleanpressure.cleanroom_planner import ReleasePlan
from cleanpressure.release_ledger import ReleaseLedger

from .contracts import Check, Report


class ReleaseAuditor:
    """Cross-check release plans, gate receipts, and persisted access state."""

    def audit_plan(self, plan: ReleasePlan) -> Report:
        zones = [item.zone_id for item in plan.actions]
        released = set(zones)
        sealed = set(plan.sealed_zones)
        checks = (
            Check("identity", bool(plan.plan_id), "plan id"),
            Check("batch", bool(plan.batch_id), "batch id"),
            Check("generation", bool(plan.generation), "rule generation"),
            Check(
                "strategy",
                plan.strategy in {"zone_scoped", "suite"},
                "known release strategy",
            ),
            Check(
                "unique",
                len(zones) == len(released),
                "zone unique",
            ),
            Check(
                "sealed_disjoint",
                not bool(released & sealed),
                "sealed disjoint",
            ),
            Check(
                "pressure_floor",
                all(item.delta_pa >= 10 for item in plan.actions),
                "delta >= 10",
            ),
            Check(
                "held_shape",
                plan.state != "held_suite"
                or (not plan.actions and bool(plan.sealed_zones)),
                "suite hold has no action",
            ),
        )
        return Report(plan.plan_id, checks)

    def audit_access(
        self,
        plan: ReleasePlan,
        receipt: GateReceipt,
        ledger: ReleaseLedger,
    ) -> Report:
        records = ledger.accesses(plan.plan_id)
        zones = [item.zone_id for item in records]
        opened = set(zones)
        checks = (
            Check(
                "receipt_zones",
                opened == set(receipt.zones),
                "receipt matches ledger",
            ),
            Check(
                "count",
                len(records) == len(receipt.zones),
                "single record each",
            ),
            Check(
                "planned_only",
                opened <= set(plan.released_zones),
                "only released zones opened",
            ),
            Check(
                "sealed_closed",
                not bool(opened & set(plan.sealed_zones)),
                "sealed zones remain closed",
            ),
            Check(
                "generation",
                all(
                    item.generation == plan.generation
                    for item in records
                ),
                "access bound to plan generation",
            ),
        )
        return Report(plan.plan_id, checks)

    def comprehensive(
        self,
        plan: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> Report:
        opened = {
            item.zone_id
            for item in ledger.accesses(plan.plan_id)
        }
        released = set(plan.released_zones)
        sealed = set(plan.sealed_zones)
        checks = (
            Check("plan", self.audit_plan(plan).passed, "plan is valid"),
            Check(
                "released",
                released <= opened,
                "all released zones opened",
            ),
            Check(
                "sealed",
                not bool(sealed & opened),
                "sealed zones not opened",
            ),
            Check(
                "single",
                len(ledger.accesses(plan.plan_id)) == len(opened),
                "one access per zone",
            ),
            Check(
                "state",
                plan.state
                in {
                    "complete",
                    "released",
                    "zone_scoped",
                    "incremental",
                    "awaiting_evidence",
                    "held_suite",
                },
                "known state",
            ),
        )
        return Report(plan.plan_id, checks)

    def failures(self, report: Report) -> tuple[str, ...]:
        return tuple(
            item.name for item in report.checks if not item.passed
        )

    def passed_count(self, report: Report) -> int:
        return sum(item.passed for item in report.checks)

    def lines(self, report: Report) -> tuple[str, ...]:
        return tuple(
            f"{item.name}:{int(item.passed)}"
            for item in report.checks
        )

    def unopened(
        self,
        plan: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> tuple[str, ...]:
        opened = {
            item.zone_id
            for item in ledger.accesses(plan.plan_id)
        }
        return tuple(
            zone
            for zone in plan.released_zones
            if zone not in opened
        )

    def unexpected(
        self,
        plan: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> tuple[str, ...]:
        opened = {
            item.zone_id
            for item in ledger.accesses(plan.plan_id)
        }
        return tuple(sorted(opened - set(plan.released_zones)))

    def status(
        self,
        plan: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> str:
        opened = {
            item.zone_id
            for item in ledger.accesses(plan.plan_id)
        }
        return "pass" if opened == set(plan.released_zones) else "fail"

    def report(
        self,
        plan: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> dict[str, object]:
        opened = {
            item.zone_id
            for item in ledger.accesses(plan.plan_id)
        }
        return {
            "plan_id": plan.plan_id,
            "status": self.status(plan, ledger),
            "released": list(plan.released_zones),
            "sealed": list(plan.sealed_zones),
            "opened": sorted(opened),
            "unopened": list(self.unopened(plan, ledger)),
            "unexpected": list(self.unexpected(plan, ledger)),
            "attempts": ledger.attempt_counts(plan.plan_id),
        }

    def handoff_report(
        self,
        plan: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> dict[str, object]:
        comprehensive = self.comprehensive(plan, ledger)
        return {
            **self.report(plan, ledger),
            "status": "pass" if comprehensive.passed else "fail",
            "checks": [
                {
                    "name": item.name,
                    "passed": item.passed,
                    "detail": item.detail,
                }
                for item in comprehensive.checks
            ],
        }

    def validation_packet(
        self,
        plan: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> dict[str, object]:
        return {
            **self.report(plan, ledger),
            "events": list(ledger.gate_events(plan.plan_id)),
            "ledger_consistency": ledger.consistency_report(),
        }

    def compare(
        self,
        before: ReleasePlan,
        after: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> dict[str, object]:
        before_open = {
            item.zone_id
            for item in ledger.accesses(before.plan_id)
        }
        after_open = {
            item.zone_id
            for item in ledger.accesses(after.plan_id)
        }
        return {
            "before": before.plan_id,
            "after": after.plan_id,
            "added": sorted(after_open - before_open),
            "removed": sorted(before_open - after_open),
            "unchanged": sorted(before_open & after_open),
            "generation_changed": (
                before.generation != after.generation
            ),
        }

    def acceptance_rows(
        self,
        plan: ReleasePlan,
        ledger: ReleaseLedger,
    ) -> list[dict[str, object]]:
        report = self.comprehensive(plan, ledger)
        return [
            {"check": item.name, "ok": item.passed}
            for item in report.checks
        ]
