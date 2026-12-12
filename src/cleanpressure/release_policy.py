"""Fixed release policy.

The duty workflow uses exactly one release strategy. Callers cannot select
between strategies through request fields: :func:`resolve_strategy` only
accepts the pinned value (or an empty/default value) and rejects every other
strategy. The pinned strategy is published in every plan and status response.
"""
from __future__ import annotations

# Pinned strategy: release every verified zone immediately; a zone that lacks
# portable-reference evidence (or fails the pressure floor) stays sealed until
# the evidence arrives. The alternative "suite" strategy exists only inside the
# planner domain model and is never selectable through the application or the
# HTTP/CLI surfaces.
RELEASE_STRATEGY = "zone_scoped"
PRESSURE_FLOOR = "10"
KNOWN_STRATEGIES = frozenset({"zone_scoped", "suite"})


class PolicyError(ValueError):
    """Raised when a caller attempts to switch the release strategy."""


def resolve_strategy(requested: str | None) -> str:
    """Return the pinned strategy, rejecting any caller override."""
    if requested is None or str(requested).strip() in {"", RELEASE_STRATEGY}:
        return RELEASE_STRATEGY
    raise PolicyError(
        f"strategy {requested!r} is not selectable; "
        f"fixed policy is {RELEASE_STRATEGY!r}"
    )


def policy_block() -> dict[str, object]:
    """Public description of the policy actually in force."""
    return {
        "strategy": RELEASE_STRATEGY,
        "selectable": False,
        "pressure_floor_pa": PRESSURE_FLOOR,
        "suite_scope": ["A", "B", "C", "D"],
        "rule": "release verified zones immediately; hold zones without "
        "portable-reference evidence or below the pressure floor",
    }
