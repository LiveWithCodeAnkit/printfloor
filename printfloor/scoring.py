"""One number for a finished plan.

The plan's text sorts late-order count, then tardiness, then changeovers.
That lexicographic order never lets hours on a Normal order outweigh one late
Rush order. The sum below does. Decision 11.
"""

from __future__ import annotations

from printfloor.config import LATE_PENALTY_HOURS, PRIORITY_WEIGHTS


def lateness_score(priority: str, late_hours: float, late_penalty: float = LATE_PENALTY_HOURS) -> float:
    """`weight * (late_penalty + late_hours)` when the order is late, else 0.

    `late_hours` is 0 when unload (or, later, pack) is at or before the due time.
    """

    if late_hours <= 1e-9:
        return 0.0
    if priority not in PRIORITY_WEIGHTS:
        raise ValueError(f"unknown priority {priority!r}")
    return PRIORITY_WEIGHTS[priority] * (late_penalty + late_hours)


def total_score(rows: list[tuple[str, float]] | tuple[tuple[str, float], ...]) -> float:
    """Sum of `lateness_score` over `(priority, late_hours)` rows."""

    return sum(lateness_score(priority, late_hours) for priority, late_hours in rows)
