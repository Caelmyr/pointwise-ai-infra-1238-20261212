from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from pathlib import Path

from cleanpressure.cleanroom_planner import ReleasePlan

from .contracts import (
    AccessRecord,
    ReleaseConflict,
    ReleaseError,
    ReleaseMissing,
    StaleRelease,
)


class ReleaseLedger:

    def __init__(self, db: str = ":memory:"):
        if str(db) != ":memory:":
            Path(db).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(
            str(db),
            check_same_thread=False,
            isolation_level=None,
        )
        self.db.row_factory = sqlite3.Row
        with self.lock:
            if str(db) != ":memory:":
                self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=NORMAL")
            schema = Path(__file__).with_name("schema.sql").read_text()
            self.db.executescript(schema)

    def close(self):
        with self.lock:
            self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def register(self, version: str, activate: bool = False):
        if not version: raise ReleaseError("version")
        with self.lock:
            self.db.execute(
                "INSERT OR IGNORE INTO rules(version,active) VALUES(?,0)",
                (version,),
            )
            if activate:
                self.activate(version)

    def activate(self, version: str):
        with self.lock:
            row = self.db.execute(
                "SELECT 1 FROM rules WHERE version=?", (version,)
            ).fetchone()
            if not row:
                raise ReleaseMissing(version)
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self.db.execute("UPDATE rules SET active=0 WHERE active=1")
                self.db.execute(
                    "UPDATE rules SET active=1 WHERE version=?", (version,)
                )
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise

    def active(self) -> str:
        with self.lock:
            row = self.db.execute(
                "SELECT version FROM rules WHERE active=1"
            ).fetchone()
        if not row:
            raise ReleaseMissing("active")
        return str(row["version"])

    def rule_history(self) -> tuple[dict[str, object], ...]:
        with self.lock:
            rows = self.db.execute(
                "SELECT version,active FROM rules ORDER BY rowid"
            ).fetchall()
        return tuple(
            {"version": str(row["version"]), "active": bool(row["active"])}
            for row in rows
        )

    def save_plan(self, plan: ReleasePlan):
        data = json.dumps(
            plan.as_dict(), sort_keys=True, separators=(",", ":")
        )
        with self.lock:
            row = self.db.execute(
                "SELECT payload FROM plans WHERE plan_id=?", (plan.plan_id,)
            ).fetchone()
            if row:
                if row["payload"] != data:
                    raise ReleaseConflict("plan")
                return
            self.db.execute(
                "INSERT INTO plans VALUES(?,?,?)",
                (plan.plan_id, plan.generation, data),
            )

    def plan(self, plan_id: str) -> ReleasePlan:
        with self.lock:
            row = self.db.execute(
                "SELECT payload FROM plans WHERE plan_id=?", (plan_id,)
            ).fetchone()
        if not row:
            raise ReleaseMissing(plan_id)
        return ReleasePlan.from_dict(json.loads(row["payload"]))

    def open_plan(
        self, plan: ReleasePlan
    ) -> tuple[tuple[AccessRecord, ...], bool]:
        if not plan.applicable:
            self.record_event(
                plan.plan_id, None, "rejected", "not_applicable"
            )
            raise ReleaseConflict("not applicable")
        with self.lock:
            if self.plan(plan.plan_id).as_dict() != plan.as_dict():
                self.record_event(
                    plan.plan_id, None, "rejected", "plan_mismatch"
                )
                raise ReleaseConflict("plan mismatch")
            try:
                active = self.active()
            except ReleaseMissing:
                self.record_event(
                    plan.plan_id, None, "rejected", "no_active_rule"
                )
                raise StaleRelease(plan.generation)
            if active != plan.generation:
                self.record_event(
                    plan.plan_id,
                    None,
                    "rejected",
                    "stale_generation",
                )
                raise StaleRelease(plan.generation)
            rows = self.accesses(plan.plan_id)
            if rows:
                self.record_event(
                    plan.plan_id,
                    None,
                    "replayed",
                    "plan_already_opened",
                )
                return rows, False
            records = []
            self.db.execute("BEGIN IMMEDIATE")
            try:
                for action in plan.actions:
                    access_id = "access-" + hashlib.sha256(
                        f"{plan.plan_id}|{action.zone_id}".encode()
                    ).hexdigest()[:16]
                    self.db.execute(
                        "INSERT INTO access_log VALUES(?,?,?,?)",
                        (
                            access_id,
                            plan.plan_id,
                            action.zone_id,
                            plan.generation,
                        ),
                    )
                    records.append(
                        AccessRecord(
                            access_id,
                            plan.plan_id,
                            action.zone_id,
                            plan.generation,
                        )
                    )
                self.record_event(
                    plan.plan_id, None, "opened", "plan_applied"
                )
                self.db.execute("COMMIT")
            except sqlite3.IntegrityError as exc:
                self.db.execute("ROLLBACK")
                raise ReleaseConflict("concurrent open") from exc
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            return tuple(records), True

    def record_event(
        self,
        plan_id: str,
        zone_id: str | None,
        outcome: str,
        reason: str,
    ) -> None:
        with self.lock:
            self.db.execute(
                "INSERT INTO gate_events"
                "(event_id,plan_id,zone_id,outcome,reason)"
                " VALUES(?,?,?,?,?)",
                (
                    "event-" + uuid.uuid4().hex,
                    plan_id,
                    zone_id,
                    outcome,
                    reason,
                ),
            )

    def accesses(self, plan_id: str | None = None):
        query = "SELECT * FROM access_log"
        params: tuple[str, ...] = ()
        if plan_id is not None:
            query += " WHERE plan_id=?"
            params = (plan_id,)
        query += " ORDER BY rowid"
        with self.lock:
            rows = self.db.execute(query, params).fetchall()
        return tuple(self._access(row) for row in rows)

    def access_count(self, plan_id: str | None = None) -> int:
        return len(self.accesses(plan_id))

    def plan_count(self) -> int:
        with self.lock:
            return int(self.db.execute("SELECT COUNT(*) FROM plans").fetchone()[0])

    def plans(self) -> tuple[str, ...]:
        with self.lock:
            rows = self.db.execute(
                "SELECT plan_id FROM plans ORDER BY rowid"
            ).fetchall()
        return tuple(str(row["plan_id"]) for row in rows)

    def applied_zones(self, batch_id: str) -> frozenset[str]:
        """Zones already opened by plans derived from one evidence batch."""
        zones: set[str] = set()
        with self.lock:
            for plan_id in self.plans():
                plan = self.plan(plan_id)
                if plan.batch_id == batch_id:
                    zones.update(
                        item.zone_id for item in self.accesses(plan_id)
                    )
        return frozenset(zones)

    def receipt(self, plan_id: str) -> dict[str, object]:
        """Reconstruct the gate receipt for a plan from persisted evidence."""
        plan = self.plan(plan_id)
        records = self.accesses(plan_id)
        return {
            "plan_id": plan_id,
            "generation": plan.generation,
            "strategy": plan.strategy,
            "zones": [item.zone_id for item in records],
            "replayed": bool(records),
            "access_ids": [item.access_id for item in records],
        }

    def gate_events(
        self, plan_id: str | None = None
    ) -> tuple[dict[str, object], ...]:
        query = "SELECT * FROM gate_events"
        params: tuple[str, ...] = ()
        if plan_id is not None:
            query += " WHERE plan_id=?"
            params = (plan_id,)
        query += " ORDER BY event_seq"
        with self.lock:
            rows = self.db.execute(query, params).fetchall()
        return tuple(
            {
                "event_id": str(row["event_id"]),
                "plan_id": str(row["plan_id"]),
                "zone_id": row["zone_id"],
                "outcome": str(row["outcome"]),
                "reason": str(row["reason"]),
            }
            for row in rows
        )

    def attempt_counts(self, plan_id: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for event in self.gate_events(plan_id):
            outcome = str(event["outcome"])
            counts[outcome] = counts.get(outcome, 0) + 1
        return dict(sorted(counts.items()))

    def consistency_report(self) -> dict[str, object]:
        issues = []
        for plan_id in self.plans():
            plan = self.plan(plan_id)
            records = self.accesses(plan_id)
            opened = {item.zone_id for item in records}
            released = set(plan.released_zones)
            sealed = set(plan.sealed_zones)
            pairs = {
                "unplanned_access": opened - released,
                "sealed_access": sealed & opened,
            }
            for code, zones in pairs.items():
                if zones:
                    issues.append(
                        {"plan_id": plan_id, "code": code, "zones": sorted(zones)}
                    )
            if len(records) != len(opened):
                issues.append(
                    {
                        "plan_id": plan_id,
                        "code": "duplicate_access",
                        "zones": sorted(opened),
                    }
                )
            if any(item.generation != plan.generation for item in records):
                issues.append(
                    {
                        "plan_id": plan_id,
                        "code": "generation_mismatch",
                        "zones": sorted(opened),
                    }
                )
        return {
            "passed": not issues,
            "plans": self.plan_count(),
            "accesses": self.access_count(),
            "issues": issues,
        }

    def report(self) -> dict[str, object]:
        rules = self.rule_history()
        records = self.accesses()
        return {
            "active": next(
                (item["version"] for item in rules if item["active"]), None
            ),
            "plans": list(self.plans()),
            "plan_count": self.plan_count(),
            "access": {
                "records": len(records),
                "zones": sorted({item.zone_id for item in records}),
                "generations": sorted(
                    {item.generation for item in records}
                ),
            },
            "events": len(self.gate_events()),
            "consistent": self.consistency_report()["passed"],
        }

    def handoff_report(self) -> dict[str, object]:
        return {
            **self.report(),
            "accesses": self.access_count(),
            "zones": [item.zone_id for item in self.accesses()],
        }

    def validation_packet(self) -> dict[str, object]:
        return {
            "rules": list(self.rule_history()),
            "plans": list(self.plans()),
            "accesses": [item.as_dict() for item in self.accesses()],
            "events": list(self.gate_events()),
            "consistency": self.consistency_report(),
        }

    @staticmethod
    def _access(row: sqlite3.Row) -> AccessRecord:
        return AccessRecord(
            str(row["access_id"]),
            str(row["plan_id"]),
            str(row["zone_id"]),
            str(row["generation"]),
        )
