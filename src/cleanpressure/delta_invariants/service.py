from __future__ import annotations

from decimal import Decimal, InvalidOperation
from statistics import median

from .contracts import DeltaSet, ZoneDelta


class DeltaInvariantService:
    """Compare primary and portable-reference pressure evidence by zone."""

    def compute(
        self,
        batch_id: str,
        readings,
        tolerance: Decimal = Decimal("1"),
    ) -> DeltaSet:
        if tolerance < 0:
            raise ValueError("tolerance must not be negative")
        zones = []
        for reading in sorted(readings, key=lambda item: item.zone_id):
            primary = reading.primary_delta
            if reading.reference_delta_pa is None:
                zones.append(
                    ZoneDelta(
                        reading.zone_id,
                        primary,
                        None,
                        None,
                        None,
                        "missing_reference",
                    )
                )
                continue
            separation = self._non_negative(primary - reading.reference_delta_pa)
            if separation > tolerance:
                zones.append(
                    ZoneDelta(
                        reading.zone_id,
                        primary,
                        reading.reference_delta_pa,
                        reading.reference_delta_pa,
                        separation,
                        "probe_bias",
                    )
                )
                continue
            zones.append(
                ZoneDelta(
                    reading.zone_id,
                    primary,
                    reading.reference_delta_pa,
                    primary,
                    separation,
                    "healthy",
                )
            )
        return DeltaSet(batch_id, tuple(zones))

    @staticmethod
    def _non_negative(value: Decimal) -> Decimal:
        try:
            return value.copy_abs()
        except InvalidOperation as exc:
            raise ValueError("invalid pressure separation") from exc

    def values(self, deltas: DeltaSet) -> dict[str, Decimal | None]:
        return {item.zone_id: item.corrected for item in deltas.zones}

    def signed_bias(self, deltas: DeltaSet) -> dict[str, Decimal | None]:
        return {
            item.zone_id: (
                None
                if item.reference is None
                else item.primary - item.reference
            )
            for item in deltas.zones
        }

    def missing(self, deltas: DeltaSet) -> tuple[str, ...]:
        return tuple(
            item.zone_id for item in deltas.zones if item.corrected is None
        )

    def biased_zones(self, deltas: DeltaSet) -> tuple[str, ...]:
        return tuple(
            item.zone_id for item in deltas.zones if item.state == "probe_bias"
        )

    def missing_reference(self, deltas: DeltaSet) -> tuple[str, ...]:
        return tuple(
            item.zone_id
            for item in deltas.zones
            if item.state == "missing_reference"
        )

    def healthy_deltas(self, deltas: DeltaSet) -> dict[str, Decimal]:
        return {
            item.zone_id: item.corrected
            for item in deltas.zones
            if item.healthy and item.corrected is not None
        }

    def complete_count(self, deltas: DeltaSet) -> int:
        return len(deltas.zones) - len(self.missing(deltas))

    def reference_coverage(self, deltas: DeltaSet) -> float:
        if not deltas.zones:
            return 0.0
        return round(self.complete_count(deltas) / len(deltas.zones), 6)

    def corrected_total(self, deltas: DeltaSet) -> Decimal:
        return sum(
            (
                item.corrected
                for item in deltas.zones
                if item.corrected is not None
            ),
            Decimal("0"),
        )

    def separation_summary(self, deltas: DeltaSet) -> dict[str, object]:
        separations = [
            item.separation
            for item in deltas.zones
            if item.separation is not None
        ]
        if not separations:
            return {
                "count": 0,
                "mean": None,
                "median": None,
                "maximum": None,
            }
        total = sum(separations, Decimal("0"))
        return {
            "count": len(separations),
            "mean": str(total / Decimal(len(separations))),
            "median": str(median(separations)),
            "maximum": str(max(separations)),
        }

    def remediation_plan(self, deltas: DeltaSet) -> dict[str, str]:
        actions = {
            "healthy": "accept",
            "probe_bias": "recalibrate_reference",
            "missing_reference": "collect_reference",
        }
        return {
            item.zone_id: actions[item.state]
            for item in deltas.zones
        }

    def state_map(self, deltas: DeltaSet) -> dict[str, str]:
        return {item.zone_id: item.state for item in deltas.zones}

    def primary_map(self, deltas: DeltaSet) -> dict[str, Decimal]:
        return {item.zone_id: item.primary for item in deltas.zones}

    def reference_map(
        self, deltas: DeltaSet
    ) -> dict[str, Decimal | None]:
        return {item.zone_id: item.reference for item in deltas.zones}

    def separation_map(
        self, deltas: DeltaSet
    ) -> dict[str, Decimal | None]:
        return {item.zone_id: item.separation for item in deltas.zones}

    def zone_lines(self, deltas: DeltaSet) -> tuple[str, ...]:
        return tuple(
            f"{item.zone_id}:{item.corrected}:{item.state}"
            for item in deltas.zones
        )

    def invariant_lines(self, deltas: DeltaSet) -> tuple[str, ...]:
        return tuple(
            f"{item.zone_id}:{item.primary}:{item.reference}:{item.separation}"
            for item in deltas.zones
        )

    def report(self, deltas: DeltaSet) -> dict[str, object]:
        return {
            "batch_id": deltas.batch_id,
            "zones": {
                item.zone_id: item.as_dict()
                for item in deltas.zones
            },
            "healthy": list(deltas.healthy_zones),
            "missing": list(self.missing(deltas)),
            "biased": list(self.biased_zones(deltas)),
            "coverage": self.reference_coverage(deltas),
            "separation": self.separation_summary(deltas),
            "remediation": self.remediation_plan(deltas),
        }

    def audit_table(self, deltas: DeltaSet) -> dict[str, object]:
        signed = self.signed_bias(deltas)
        remediation = self.remediation_plan(deltas)
        return {
            "batch_id": deltas.batch_id,
            "rows": [
                {
                    **item.as_dict(),
                    "signed_bias": (
                        None
                        if signed[item.zone_id] is None
                        else str(signed[item.zone_id])
                    ),
                    "remediation": remediation[item.zone_id],
                }
                for item in deltas.zones
            ],
        }

    def validation_packet(self, deltas: DeltaSet) -> dict[str, object]:
        return {
            "batch_id": deltas.batch_id,
            "zones": {
                item.zone_id: {
                    "primary_delta": str(item.primary),
                    "reference_delta": (
                        None if item.reference is None else str(item.reference)
                    ),
                    "corrected_delta": (
                        None if item.corrected is None else str(item.corrected)
                    ),
                    "separation": (
                        None if item.separation is None else str(item.separation)
                    ),
                    "state": item.state,
                }
                for item in deltas.zones
            },
            "healthy": list(deltas.healthy_zones),
            "missing": list(self.missing_reference(deltas)),
            "biased": list(self.biased_zones(deltas)),
            "coverage": self.reference_coverage(deltas),
        }

    def validation_checks(
        self, deltas: DeltaSet
    ) -> list[dict[str, object]]:
        ids = tuple(item.zone_id for item in deltas.zones)
        corrected = tuple(
            item.corrected
            for item in deltas.zones
            if item.corrected is not None
        )
        return [
            {"check": "ordered", "ok": ids == tuple(sorted(ids))},
            {"check": "unique", "ok": len(ids) == len(set(ids))},
            {
                "check": "coverage",
                "ok": 0 <= self.reference_coverage(deltas) <= 1,
            },
            {
                "check": "thresholded",
                "ok": all(
                    item.state == "healthy"
                    for item in deltas.zones
                    if item.separation is not None
                    and item.separation <= Decimal("1")
                ),
            },
            {
                "check": "finite",
                "ok": all(value.is_finite() for value in corrected),
            },
        ]

    def all_healthy(self, deltas: DeltaSet) -> bool:
        return (
            bool(deltas.zones)
            and len(deltas.healthy_zones) == len(deltas.zones)
        )

    def status(self, deltas: DeltaSet) -> str:
        if not deltas.zones:
            return "empty"
        if self.all_healthy(deltas):
            return "complete"
        return "partial" if deltas.healthy_zones else "sealed"
