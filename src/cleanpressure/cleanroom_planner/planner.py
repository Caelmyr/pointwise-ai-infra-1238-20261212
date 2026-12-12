from __future__ import annotations

import hashlib
import json
from decimal import Decimal

from cleanpressure.zone_readiness import ReadinessReport

from .contracts import ReleaseAction, ReleasePlan


class CleanroomPlanner:
    """Create a deterministic release plan from zone readiness evidence."""

    def plan(
        self,
        report: ReadinessReport,
        generation: str,
        strategy: str,
        applied=(),
    ) -> ReleasePlan:
        if strategy not in {"zone_scoped", "suite"}:
            raise ValueError("strategy")
        if not generation:
            raise ValueError("generation")
        applied_zones = frozenset(applied)
        known = {item.zone_id for item in report.zones}
        if not applied_zones <= known:
            raise ValueError("applied zone is not in readiness report")

        if strategy == "suite" and not report.complete:
            actions = ()
            sealed = tuple(item.zone_id for item in report.zones)
            state = "held_suite"
        else:
            actions = tuple(
                ReleaseAction(item.zone_id, item.delta)
                for item in report.zones
                if item.ready and item.zone_id not in applied_zones
            )
            sealed = tuple(
                item.zone_id
                for item in report.zones
                if not item.ready
            )
            state = self._state(report, applied_zones, actions)

        payload = {
            "batch": report.batch_id,
            "gen": generation,
            "strategy": strategy,
            "applied": sorted(applied_zones),
            "zones": [
                [item.zone_id, str(item.delta_pa)]
                for item in actions
            ],
            "sealed": list(sealed),
        }
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        plan_id = "release-" + hashlib.sha256(encoded).hexdigest()[:18]
        return ReleasePlan(
            plan_id,
            report.batch_id,
            generation,
            strategy,
            actions,
            sealed,
            state,
        )

    @staticmethod
    def _state(
        report: ReadinessReport,
        applied: frozenset[str],
        actions: tuple[ReleaseAction, ...],
    ) -> str:
        if applied and actions:
            return "incremental"
        if report.complete and not actions:
            return "released"
        if report.complete:
            return "complete"
        if not actions:
            return "awaiting_evidence"
        return "zone_scoped"

    def released_zones(self, plan: ReleasePlan) -> tuple[str, ...]:
        return plan.released_zones

    def released_count(self, plan: ReleasePlan) -> int:
        return len(plan.actions)

    def sealed_count(self, plan: ReleasePlan) -> int:
        return len(plan.sealed_zones)

    def held_count(self, plan: ReleasePlan) -> int:
        return self.sealed_count(plan)

    def zone_count(self, plan: ReleasePlan) -> int:
        return self.released_count(plan) + self.sealed_count(plan)

    def action_count(self, plan: ReleasePlan) -> int:
        return self.released_count(plan)

    def delta_map(self, plan: ReleasePlan) -> dict[str, Decimal]:
        return {
            item.zone_id: item.delta_pa
            for item in plan.actions
        }

    def action_map(self, plan: ReleasePlan) -> dict[str, str]:
        return plan.zone_map()

    def lines(self, plan: ReleasePlan) -> tuple[str, ...]:
        return tuple(
            f"{item.zone_id}:{item.delta_pa}"
            for item in plan.actions
        )

    def action_lines(self, plan: ReleasePlan) -> tuple[str, ...]:
        return tuple(
            f"{item.zone_id}:{item.action}:{item.delta_pa}"
            for item in plan.actions
        )

    def minimum_delta(self, plan: ReleasePlan) -> Decimal | None:
        values = [item.delta_pa for item in plan.actions]
        return min(values) if values else None

    def maximum_delta(self, plan: ReleasePlan) -> Decimal | None:
        values = [item.delta_pa for item in plan.actions]
        return max(values) if values else None

    def has_actions(self, plan: ReleasePlan) -> bool:
        return bool(plan.actions)

    def is_complete(self, plan: ReleasePlan) -> bool:
        return not plan.sealed_zones

    def all_released(self, plan: ReleasePlan) -> bool:
        return self.is_complete(plan)

    def checksum(self, plan: ReleasePlan) -> str:
        payload = json.dumps(
            plan.as_dict(),
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        return hashlib.sha256(payload).hexdigest()

    def action_matrix(
        self, plan: ReleasePlan
    ) -> list[dict[str, object]]:
        return [
            {
                "zone": item.zone_id,
                "delta": str(item.delta_pa),
                "action": item.action,
                "generation": plan.generation,
            }
            for item in plan.actions
        ]

    def coverage(self, plan: ReleasePlan) -> dict[str, object]:
        released = set(plan.released_zones)
        sealed = set(plan.sealed_zones)
        all_zones = released | sealed
        return {
            "released": len(released),
            "sealed": len(sealed),
            "total": len(all_zones),
            "partitioned": not bool(released & sealed),
            "applicable": plan.applicable,
        }

    def compare(
        self,
        left: ReleasePlan,
        right: ReleasePlan,
    ) -> dict[str, object]:
        left_zones = set(left.released_zones)
        right_zones = set(right.released_zones)
        return {
            "left": left.plan_id,
            "right": right.plan_id,
            "common": sorted(left_zones & right_zones),
            "left_only": sorted(left_zones - right_zones),
            "right_only": sorted(right_zones - left_zones),
            "same_scope": left_zones == right_zones,
            "same_generation": left.generation == right.generation,
        }

    def incremental_delta(
        self,
        previous: ReleasePlan,
        current: ReleasePlan,
    ) -> dict[str, object]:
        before = set(previous.released_zones)
        after = set(current.released_zones)
        return {
            "added": sorted(after - before),
            "removed": sorted(before - after),
            "unchanged": sorted(before & after),
            "generation_changed": (
                previous.generation != current.generation
            ),
        }

    def report(self, plan: ReleasePlan) -> dict[str, object]:
        return {
            "plan_id": plan.plan_id,
            "batch_id": plan.batch_id,
            "generation": plan.generation,
            "strategy": plan.strategy,
            "state": plan.state,
            "actions": [item.as_dict() for item in plan.actions],
            "sealed": list(plan.sealed_zones),
            "coverage": self.coverage(plan),
            "checksum": self.checksum(plan),
        }

    def handoff_report(self, plan: ReleasePlan) -> dict[str, object]:
        return {
            **self.report(plan),
            "minimum_delta": (
                None
                if self.minimum_delta(plan) is None
                else str(self.minimum_delta(plan))
            ),
            "maximum_delta": (
                None
                if self.maximum_delta(plan) is None
                else str(self.maximum_delta(plan))
            ),
        }

    def validation_packet(self, plan: ReleasePlan) -> dict[str, object]:
        return {
            "plan_id": plan.plan_id,
            "batch_id": plan.batch_id,
            "generation": plan.generation,
            "strategy": plan.strategy,
            "state": plan.state,
            "actions": {
                item.zone_id: {
                    "delta": str(item.delta_pa),
                    "action": item.action,
                }
                for item in plan.actions
            },
            "sealed": list(plan.sealed_zones),
            "checksum": self.checksum(plan),
        }

    def acceptance_rows(
        self, plan: ReleasePlan
    ) -> list[dict[str, object]]:
        ids = [item.zone_id for item in plan.actions]
        return [
            {"check": "plan_id", "ok": bool(plan.plan_id)},
            {"check": "batch", "ok": bool(plan.batch_id)},
            {"check": "generation", "ok": bool(plan.generation)},
            {
                "check": "strategy",
                "ok": plan.strategy in {"zone_scoped", "suite"},
            },
            {"check": "unique", "ok": len(ids) == len(set(ids))},
            {
                "check": "disjoint",
                "ok": not bool(set(ids) & set(plan.sealed_zones)),
            },
            {
                "check": "floor",
                "ok": all(item.delta_pa >= 10 for item in plan.actions),
            },
            {
                "check": "checksum",
                "ok": len(self.checksum(plan)) == 64,
            },
        ]
