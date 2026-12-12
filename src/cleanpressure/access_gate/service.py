from __future__ import annotations

from cleanpressure.release_ledger import ReleaseLedger, ReleaseMissing, StaleRelease, ReleaseConflict

from .contracts import AccessError, AccessConflictError, StaleAccessError, GateReceipt


class AccessGate:
    """Execute release plans and verify per-zone admission."""

    def __init__(self, ledger: ReleaseLedger):
        self.ledger = ledger

    def open(self, plan_id: str) -> GateReceipt:
        try:
            plan = self.ledger.plan(plan_id)
            records, created = self.ledger.open_plan(plan)
        except ReleaseMissing as exc:
            self.ledger.record_event(
                plan_id,
                None,
                "rejected",
                "unknown_plan",
            )
            raise AccessError("unknown plan") from exc
        except StaleRelease as exc:
            raise StaleAccessError(str(exc)) from exc
        except ReleaseConflict as exc:
            raise AccessConflictError(str(exc)) from exc
        except Exception as exc:
            raise AccessError(str(exc)) from exc
        receipt = GateReceipt(
            plan_id,
            tuple(item.zone_id for item in records),
            not created,
        )
        return receipt

    def authorize(
        self, plan_id: str, zone_id: str
    ) -> dict[str, object]:
        plan = self.ledger.plan(plan_id)
        if zone_id in plan.sealed_zones:
            self.ledger.record_event(
                plan_id,
                zone_id,
                "rejected",
                "sealed_zone",
            )
            return self._admission(plan_id, zone_id, False, "sealed_zone")
        if zone_id not in set(plan.released_zones):
            self.ledger.record_event(
                plan_id,
                zone_id,
                "rejected",
                "zone_not_released",
            )
            return self._admission(
                plan_id,
                zone_id,
                False,
                "zone_not_released",
            )
        try:
            receipt = self.open(plan_id)
        except StaleAccessError:
            self.ledger.record_event(
                plan_id,
                zone_id,
                "rejected",
                "stale_generation",
            )
            return self._admission(
                plan_id,
                zone_id,
                False,
                "stale_generation",
            )
        allowed = zone_id in receipt.zones
        return self._admission(
            plan_id,
            zone_id,
            allowed,
            "released" if allowed else "receipt_mismatch",
        )

    def verify(
        self, plan_id: str, zone_id: str
    ) -> dict[str, object]:
        try:
            plan = self.ledger.plan(plan_id)
        except ReleaseMissing:
            return self._admission(
                plan_id,
                zone_id,
                False,
                "unknown_plan",
            )
        if zone_id in plan.sealed_zones:
            return self._admission(
                plan_id,
                zone_id,
                False,
                "sealed_zone",
            )
        if zone_id not in set(plan.released_zones):
            return self._admission(
                plan_id,
                zone_id,
                False,
                "zone_not_released",
            )
        if self.ledger.active() != plan.generation:
            return self._admission(
                plan_id,
                zone_id,
                False,
                "stale_generation",
            )
        opened = {item.zone_id for item in self.ledger.accesses(plan_id)}
        reason = "opened" if zone_id in opened else "plan_not_applied"
        return self._admission(
            plan_id,
            zone_id,
            zone_id in opened,
            reason,
        )

    def batch_open(
        self, plan_ids
    ) -> tuple[dict[str, object], ...]:
        results = []
        for plan_id in plan_ids:
            try:
                receipt = self.open(plan_id)
            except AccessError as exc:
                results.append(
                    {
                        "plan_id": plan_id,
                        "opened": False,
                        "error": str(exc),
                    }
                )
            else:
                results.append(
                    {
                        "plan_id": plan_id,
                        "opened": True,
                        "receipt": receipt.as_dict(),
                    }
                )
        return tuple(results)

    def accesses(self, plan_id: str):
        return tuple(
            item.as_dict()
            for item in self.ledger.accesses(plan_id)
        )

    def zones(self, plan_id: str) -> tuple[str, ...]:
        return tuple(
            item.zone_id
            for item in self.ledger.accesses(plan_id)
        )

    def expected_zones(self, plan_id: str) -> tuple[str, ...]:
        return self.ledger.plan(plan_id).released_zones

    def sealed_zones(self, plan_id: str) -> tuple[str, ...]:
        return self.ledger.plan(plan_id).sealed_zones

    def unopened(self, plan_id: str) -> tuple[str, ...]:
        opened = set(self.zones(plan_id))
        return tuple(
            zone
            for zone in self.expected_zones(plan_id)
            if zone not in opened
        )

    def has_access(self, plan_id: str, zone_id: str) -> bool:
        return zone_id in set(self.zones(plan_id))

    def zone_count(self, plan_id: str) -> int:
        return len(self.zones(plan_id))

    def opened(self, plan_id: str) -> int:
        return self.zone_count(plan_id)

    def status(self, plan_id: str) -> str:
        return "open" if self.zone_count(plan_id) > 0 else "closed"

    def lifecycle_status(self, plan_id: str) -> str:
        plan = self.ledger.plan(plan_id)
        if self.ledger.active() != plan.generation:
            return "stale"
        opened = set(self.zones(plan_id))
        if not opened:
            return "planned"
        if opened == set(plan.released_zones):
            return "fully_opened"
        return "partially_opened"

    def coverage(self, plan_id: str) -> dict[str, object]:
        plan = self.ledger.plan(plan_id)
        opened = set(self.zones(plan_id))
        expected = set(plan.released_zones)
        return {
            "expected": len(expected),
            "opened": len(opened),
            "unopened": sorted(expected - opened),
            "unexpected": sorted(opened - expected),
            "sealed": list(plan.sealed_zones),
            "ratio": (
                0.0
                if not expected
                else round(len(opened & expected) / len(expected), 6)
            ),
        }

    def lines(self, plan_id: str) -> tuple[str, ...]:
        return tuple(
            f"{item.zone_id}:{item.generation}"
            for item in self.ledger.accesses(plan_id)
        )

    def report(self, plan_id: str) -> dict[str, object]:
        plan = self.ledger.plan(plan_id)
        records = self.ledger.accesses(plan_id)
        return {
            "plan_id": plan_id,
            "status": self.status(plan_id),
            "lifecycle": self.lifecycle_status(plan_id),
            "zones": [item.zone_id for item in records],
            "count": len(records),
            "expected": list(plan.released_zones),
            "sealed": list(plan.sealed_zones),
            "unopened": list(self.unopened(plan_id)),
            "coverage": self.coverage(plan_id),
        }

    def validation_packet(self, plan_id: str) -> dict[str, object]:
        return {
            **self.report(plan_id),
            "records": self.accesses(plan_id),
            "events": list(self.ledger.gate_events(plan_id)),
            "attempt_counts": self.ledger.attempt_counts(plan_id),
        }

    def acceptance_rows(
        self, plan_id: str
    ) -> list[dict[str, object]]:
        plan = self.ledger.plan(plan_id)
        records = self.ledger.accesses(plan_id)
        zones = [item.zone_id for item in records]
        opened = set(zones)
        expected = set(plan.released_zones)
        try:
            self.ledger.plan(plan_id)
            known_plan = True
        except ReleaseMissing:
            known_plan = False
        return [
            {"check": "plan", "ok": known_plan},
            {
                "check": "unique",
                "ok": len(zones) == len(set(zones)),
            },
            {
                "check": "planned_only",
                "ok": opened <= expected,
            },
            {
                "check": "sealed_closed",
                "ok": not bool(opened & set(plan.sealed_zones)),
            },
            {
                "check": "generation",
                "ok": all(
                    item.generation == plan.generation
                    for item in records
                ),
            },
        ]

    @staticmethod
    def _admission(
        plan_id: str,
        zone_id: str,
        allowed: bool,
        reason: str,
    ) -> dict[str, object]:
        return {
            "plan_id": plan_id,
            "zone_id": zone_id,
            "allowed": allowed,
            "reason": reason,
        }
