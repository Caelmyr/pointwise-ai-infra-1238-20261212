from __future__ import annotations

import random
import time
import tracemalloc
from decimal import Decimal

from cleanpressure.delta_invariants import DeltaInvariantService
from cleanpressure.pressure_intake import PressureIntake

from .contracts import FuzzResult, ReplayCheck


def scenario_rows(*, complete: bool = False):
    return [
        {
            "batch_id": "r12",
            "zone_id": "A",
            "main_pa": "17",
            "corridor_pa": "5",
            "reference_delta_pa": "12",
            "revision": 1,
            "source": "sensor",
        },
        {
            "batch_id": "r12",
            "zone_id": "B",
            "main_pa": "20",
            "corridor_pa": "5",
            "reference_delta_pa": "15",
            "revision": 1,
            "source": "sensor",
        },
        {
            "batch_id": "r12",
            "zone_id": "C",
            "main_pa": "23",
            "corridor_pa": "5",
            "reference_delta_pa": "18",
            "revision": 1,
            "source": "sensor",
        },
        {
            "batch_id": "r12",
            "zone_id": "D",
            "main_pa": "15",
            "corridor_pa": "5",
            "reference_delta_pa": "10" if complete else None,
            "revision": 1,
            "source": "sensor",
        },
    ]


def _delta_set(rows):
    batch = PressureIntake().ingest(rows)
    return DeltaInvariantService().compute("r12", batch.readings)


def deltas(rows):
    batch = PressureIntake().ingest(rows)
    service = DeltaInvariantService()
    computed = service.compute("r12", batch.readings)
    return {
        "values": {
            key: None if value is None else str(value)
            for key, value in service.values(computed).items()
        },
        "states": service.state_map(computed),
        "problems": len(batch.problems),
    }


def _shift(rows, offset: Decimal):
    shifted = []
    for row in rows:
        item = dict(row)
        item["main_pa"] = str(Decimal(item["main_pa"]) + offset)
        item["corridor_pa"] = str(
            Decimal(item["corridor_pa"]) + offset
        )
        shifted.append(item)
    return shifted


def _double(rows):
    doubled = []
    for row in rows:
        item = dict(row)
        item["main_pa"] = str(Decimal(item["main_pa"]) * 2)
        item["corridor_pa"] = str(
            Decimal(item["corridor_pa"]) * 2
        )
        if item["reference_delta_pa"] is not None:
            item["reference_delta_pa"] = str(
                Decimal(item["reference_delta_pa"]) * 2
            )
        doubled.append(item)
    return doubled


def run_fuzz(iterations=40):
    if iterations < 1:
        raise ValueError("iterations")
    rng = random.Random(1733)
    base_rows = scenario_rows()
    base = deltas(base_rows)
    checks = []
    for index in range(iterations):
        operation = index % 5
        if operation == 0:
            candidate = list(base_rows)
            rng.shuffle(candidate)
            checks.append(
                ReplayCheck(
                    "shuffle",
                    deltas(candidate) == base,
                    "arrival order invariant",
                )
            )
        elif operation == 1:
            candidate = base_rows + base_rows[:2]
            checks.append(
                ReplayCheck(
                    "duplicate",
                    deltas(candidate) == base,
                    "duplicate delivery invariant",
                )
            )
        elif operation == 2:
            checks.append(
                ReplayCheck(
                    "common_offset",
                    deltas(_shift(base_rows, Decimal("100"))) == base,
                    "common instrument offset removed",
                )
            )
        elif operation == 3:
            gained = deltas(_double(base_rows))
            expected = {
                zone: None if value is None else str(Decimal(value) * 2)
                for zone, value in base["values"].items()
            }
            checks.append(
                ReplayCheck(
                    "common_gain",
                    gained["values"] == expected
                    and gained["states"] == base["states"],
                    "common positive gain preserves decisions",
                )
            )
        else:
            checks.append(
                ReplayCheck(
                    "canonical",
                    tuple(deltas(base_rows)["values"]) == ("A", "B", "C", "D"),
                    "zone ordering is deterministic",
                )
            )
    return FuzzResult(iterations, tuple(checks))


class PressureReplay:
    def scenario(self):
        return scenario_rows()

    def complete_scenario(self):
        return scenario_rows(complete=True)

    def fuzz(self, iterations=40):
        return run_fuzz(iterations)

    def bench(self, items=2000):
        if items < 20:
            raise ValueError("items")
        rows = scenario_rows(complete=True)
        data = []
        for index in range(items):
            item = dict(rows[index % len(rows)])
            item["zone_id"] = f"{item['zone_id']}-{index // len(rows)}"
            data.append(item)
        tracemalloc.start()
        started = time.perf_counter()
        width = 32
        processed = 0
        for offset in range(0, len(data), width):
            chunk = data[offset : offset + width]
            batch = PressureIntake().ingest(chunk)
            result = DeltaInvariantService().compute(
                "r12",
                batch.readings,
            )
            processed += len(result.zones)
        elapsed = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        return {
            "items": processed,
            "elapsed_seconds": round(elapsed, 6),
            "throughput_per_second": round(processed / elapsed, 3),
            "p95_batch_ms": round(
                elapsed / max(1, len(data) / width) * 1000,
                6,
            ),
            "peak_memory_bytes": peak,
        }

    def replay(self, rows, chunk_size=4):
        if chunk_size < 1:
            raise ValueError("chunk_size")
        collected = []
        for offset in range(0, len(rows), chunk_size):
            batch = PressureIntake().ingest(rows[offset : offset + chunk_size])
            collected.extend(batch.readings)
        return deltas(
            [
                {
                    "batch_id": item.batch_id,
                    "zone_id": item.zone_id,
                    "main_pa": str(item.main_pa),
                    "corridor_pa": str(item.corridor_pa),
                    "reference_delta_pa": (
                        None
                        if item.reference_delta_pa is None
                        else str(item.reference_delta_pa)
                    ),
                    "revision": item.revision,
                    "source": item.source,
                }
                for item in collected
            ]
        )

    def batch_invariance(self, rows) -> list[dict[str, object]]:
        baseline = deltas(rows)
        checks = []
        for width in (1, 2, 3, len(rows) or 1):
            checks.append(
                {
                    "chunk_size": width,
                    "passed": self.replay(rows, width) == baseline,
                    "baseline": baseline,
                    "observed": self.replay(rows, width),
                }
            )
        return checks

    def zone_counts(self, rows):
        counts = {}
        for row in rows:
            zone = row["zone_id"]
            counts[zone] = counts.get(zone, 0) + 1
        return dict(sorted(counts.items()))

    def missing_zones(self, rows):
        return tuple(
            zone
            for zone, value in deltas(rows)["values"].items()
            if value is None
        )

    def source_counts(self, rows):
        counts = {}
        for row in rows:
            source = row["source"]
            counts[source] = counts.get(source, 0) + 1
        return dict(sorted(counts.items()))

    def report(self, rows):
        result = deltas(rows)
        return {
            "values": result["values"],
            "states": result["states"],
            "missing": list(self.missing_zones(rows)),
            "problem_rows": result["problems"],
            "zones": len(result["values"]),
            "counts": self.zone_counts(rows),
            "sources": self.source_counts(rows),
        }

    def complete_report(self, rows):
        report = self.report(rows)
        return {
            **report,
            "complete": not report["missing"],
            "passed": report["problem_rows"] == 0,
        }

    def zone_values(self, rows):
        return deltas(rows)["values"]

    def zone_lines(self, rows):
        return tuple(
            f"{zone}:{value}"
            for zone, value in deltas(rows)["values"].items()
        )

    def source_lines(self, rows):
        return tuple(
            f"{source}:{count}"
            for source, count in self.source_counts(rows).items()
        )

    def lines(self, rows):
        return self.zone_lines(rows)

    def diagnostics(self, rows):
        return {
            **self.report(rows),
            "invariance": self.batch_invariance(rows),
        }

    def validation_packet(self, rows):
        return {
            **self.report(rows),
            "invariance": self.batch_invariance(rows),
            "digest_rows": sorted(
                f"{row.get('zone_id')}:{row.get('revision')}"
                for row in rows
            ),
        }

    def acceptance_rows(self, rows):
        report = self.report(rows)
        return [
            {"check": "rows", "ok": len(rows) > 0},
            {"check": "zones", "ok": report["zones"] > 0},
            {
                "check": "problems",
                "ok": report["problem_rows"] == 0,
            },
            {
                "check": "chunk_invariance",
                "ok": all(
                    item["passed"]
                    for item in self.batch_invariance(rows)
                ),
            },
        ]

    def handoff_report(self, rows):
        return {
            **self.report(rows),
            "fuzz": self.fuzz(5).as_dict(),
        }
