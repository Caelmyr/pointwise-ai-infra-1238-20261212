from __future__ import annotations

from collections import Counter
from decimal import Decimal

from cleanpressure.delta_invariants import DeltaSet

from .contracts import ReadinessReport, ZoneState


class ZoneReadinessGate:
    """Turn pressure evidence into an auditable zone admission decision."""

    def evaluate(
        self,
        deltas: DeltaSet,
        minimum: Decimal = Decimal("10"),
        blocked: frozenset[str] = frozenset(),
    ) -> ReadinessReport:
        if minimum < 0:
            raise ValueError("minimum must not be negative")
        zones = []
        for delta in deltas.zones:
            reasons = []
            if delta.zone_id in blocked:
                reasons.append("input_conflict")
            if delta.corrected is None:
                reasons.append(delta.state)
            else:
                if delta.corrected < minimum:
                    reasons.append("below_pressure_floor")
                if delta.state != "healthy":
                    reasons.append(delta.state)
            zones.append(
                ZoneState(
                    delta.zone_id,
                    not reasons,
                    delta.corrected,
                    tuple(dict.fromkeys(reasons)),
                )
            )
        return ReadinessReport(deltas.batch_id, tuple(zones))

    def reason_map(self, report: ReadinessReport) -> dict[str, list[str]]:
        return {
            item.zone_id: list(item.reasons)
            for item in report.zones
            if item.reasons
        }

    def reason_counts(self, report: ReadinessReport) -> dict[str, int]:
        counter = Counter(
            reason
            for item in report.zones
            for reason in item.reasons
        )
        return dict(sorted(counter.items()))

    def ready_count(self, report: ReadinessReport) -> int:
        return len(report.ready_zones)

    def sealed_count(self, report: ReadinessReport) -> int:
        return len(report.sealed_zones)

    def ready_ratio(self, report: ReadinessReport) -> float:
        if not report.zones:
            return 0.0
        return round(len(report.ready_zones) / len(report.zones), 6)

    def status(self, report: ReadinessReport) -> str:
        if not report.zones:
            return "empty"
        if report.complete:
            return "complete"
        return "partial" if report.ready_zones else "sealed"

    def missing(self, report: ReadinessReport) -> tuple[str, ...]:
        return tuple(
            item.zone_id for item in report.zones if item.delta is None
        )

    def low_pressure(self, report: ReadinessReport) -> tuple[str, ...]:
        return tuple(
            item.zone_id
            for item in report.zones
            if "below_pressure_floor" in item.reasons
        )

    def conflict_zones(self, report: ReadinessReport) -> tuple[str, ...]:
        return tuple(
            item.zone_id
            for item in report.zones
            if "input_conflict" in item.reasons
        )

    def admission_map(self, report: ReadinessReport) -> dict[str, bool]:
        return {item.zone_id: item.ready for item in report.zones}

    def delta_map(
        self, report: ReadinessReport
    ) -> dict[str, str | None]:
        return {
            item.zone_id: (
                None if item.delta is None else str(item.delta)
            )
            for item in report.zones
        }

    def ready_lines(self, report: ReadinessReport) -> tuple[str, ...]:
        return tuple(
            f"{item.zone_id}:{item.delta}"
            for item in report.zones
            if item.ready
        )

    def sealed_lines(self, report: ReadinessReport) -> tuple[str, ...]:
        return tuple(
            f"{item.zone_id}:{','.join(item.reasons)}"
            for item in report.zones
            if not item.ready
        )

    def readiness_matrix(
        self, report: ReadinessReport
    ) -> list[dict[str, object]]:
        return [
            {
                "zone": item.zone_id,
                "ready": item.ready,
                "delta": (
                    None if item.delta is None else str(item.delta)
                ),
                "reasons": list(item.reasons),
                "action": self.next_action(item),
            }
            for item in report.zones
        ]

    def next_action(self, state: ZoneState) -> str:
        if state.ready:
            return "include_in_release_plan"
        if "input_conflict" in state.reasons:
            return "resolve_sensor_conflict"
        if "missing_reference" in state.reasons:
            return "collect_portable_reference"
        if "probe_bias" in state.reasons:
            return "recalibrate_pressure_chain"
        if "below_pressure_floor" in state.reasons:
            return "restore_pressure_or_close_zone"
        return "manual_review"

    def priority(self, state: ZoneState) -> int:
        if state.ready:
            return 0
        if "input_conflict" in state.reasons:
            return 1
        if "missing_reference" in state.reasons:
            return 2
        if "probe_bias" in state.reasons:
            return 3
        return 4

    def intervention_queue(
        self, report: ReadinessReport
    ) -> tuple[dict[str, object], ...]:
        blocked = [
            item for item in report.zones if not item.ready
        ]
        blocked.sort(key=lambda item: (self.priority(item), item.zone_id))
        return tuple(
            {
                "zone": item.zone_id,
                "priority": self.priority(item),
                "action": self.next_action(item),
                "reasons": list(item.reasons),
            }
            for item in blocked
        )

    def coverage_report(
        self, report: ReadinessReport
    ) -> dict[str, object]:
        return {
            "batch": report.batch_id,
            "zones": len(report.zones),
            "ready": self.ready_count(report),
            "sealed": self.sealed_count(report),
            "ratio": self.ready_ratio(report),
            "reason_counts": self.reason_counts(report),
            "complete": report.complete,
        }

    def report(self, report: ReadinessReport) -> dict[str, object]:
        return {
            "batch_id": report.batch_id,
            "status": self.status(report),
            "complete": report.complete,
            "ready": list(report.ready_zones),
            "sealed": list(report.sealed_zones),
            "zones": {
                item.zone_id: item.as_dict()
                for item in report.zones
            },
            "coverage": self.coverage_report(report),
            "interventions": list(self.intervention_queue(report)),
        }

    def handoff_report(
        self, report: ReadinessReport
    ) -> dict[str, object]:
        return {
            "batch": report.batch_id,
            "status": self.status(report),
            "complete": report.complete,
            "ready": list(report.ready_zones),
            "sealed": list(report.sealed_zones),
            "reason_map": self.reason_map(report),
            "interventions": list(self.intervention_queue(report)),
        }

    def acceptance_rows(
        self, report: ReadinessReport
    ) -> list[dict[str, object]]:
        ready = set(report.ready_zones)
        sealed = set(report.sealed_zones)
        ids = [item.zone_id for item in report.zones]
        return [
            {"check": "batch", "ok": bool(report.batch_id)},
            {
                "check": "complete",
                "ok": isinstance(report.complete, bool),
            },
            {"check": "unique", "ok": len(ids) == len(set(ids))},
            {"check": "partition", "ok": not (ready & sealed)},
            {
                "check": "accounted",
                "ok": ready | sealed == set(ids),
            },
            {
                "check": "reasons",
                "ok": all(
                    item.reasons or item.ready
                    for item in report.zones
                ),
            },
        ]
