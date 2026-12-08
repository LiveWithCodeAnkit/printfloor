"""One number for a finished plan, then the full-week comparison.

Lateness is parts-ready versus due, and after packing it is the technician
pack time versus due. MJF parts are ready at unload plus the off-machine cool.
The lexicographic order in AGENT_PLAN §4.1 is not used. Decision 11.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from printfloor.config import (
    BED_PACK_FRACTION,
    HORIZON_END,
    LATE_PENALTY_HOURS,
    ORIENTATION_POLICIES,
    PACKING_DENSITIES,
    PLAN_START,
    PRIORITY_WEIGHTS,
    RUSH_POLICIES,
    SLS_COOLDOWN_BASIS,
)
from printfloor.models import Build, Machine, Order, Overrides
from printfloor.postproc import OrderOutcome, PackResult, pack_orders

__all__ = [
    "hours_late",
    "lateness_score",
    "total_score",
    "present",
    "machine_idle_hours",
]


def lateness_score(priority: str, late_hours: float, late_penalty: float = LATE_PENALTY_HOURS) -> float:
    """`weight * (late_penalty + late_hours)` when the order is late, else 0.

    `late_hours` is 0 when parts are ready (or packed) at or before the due time.
    """

    if late_hours <= 1e-9:
        return 0.0
    if priority not in PRIORITY_WEIGHTS:
        raise ValueError(f"unknown priority {priority!r}")
    return PRIORITY_WEIGHTS[priority] * (late_penalty + late_hours)


def total_score(rows: list[tuple[str, float]] | tuple[tuple[str, float], ...]) -> float:
    """Sum of `lateness_score` over `(priority, late_hours)` rows."""

    return sum(lateness_score(priority, late_hours) for priority, late_hours in rows)


@dataclass(frozen=True)
class Scenario:
    rush_policy: str
    orientation_policy: str
    cooldown_basis: str
    packing_density: float
    dye_pooling: str
    use_alternatives: bool
    ready_score: float
    packed_score: float
    late_ready: int
    late_packed: int
    print_limited: int
    labour_limited: int
    spill_builds: int
    n_builds: int
    ready_late_ids: tuple[str, ...]
    packed_late_ids: tuple[str, ...]
    result_report: str
    outcomes: tuple[OrderOutcome, ...]
    builds: tuple[Build, ...]


def hours_late(ready: datetime, due: datetime) -> float:
    if ready <= due:
        return 0.0
    return (ready - due).total_seconds() / 3600


def machine_idle_hours(
    machines: tuple[Machine, ...],
    builds: tuple[Build, ...],
    overrides: Overrides,
) -> dict[str, float]:
    """Hours a machine is free between its Monday free time and Saturday 20:00.

    Busy time is clipped to that window. Work past the horizon is spill, not idle.
    """

    idle: dict[str, float] = {}
    for machine in machines:
        initial = overrides.machine_initial.get(machine.machine_id)
        free = initial.free_at if initial is not None else PLAN_START
        window_start = max(free, PLAN_START)
        window = (HORIZON_END - window_start).total_seconds() / 3600
        intervals: list[tuple[datetime, datetime]] = []
        for build in builds:
            if build.machine_id != machine.machine_id or build.unload is None:
                continue
            start = build.changeover_start or build.start
            if start is None:
                continue
            begin = max(start, window_start)
            end = min(build.unload, HORIZON_END)
            if end > begin:
                intervals.append((begin, end))
        idle[machine.machine_id] = max(0.0, window - _merged_hours(intervals))
    return idle


def present(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
    forced: "PlanSettings | None",
    scenario_path: Path,
) -> str:
    """Score the sweep, write `scenario_path`, and return the chosen plan's text."""

    from printfloor.planner import PlanSettings, plan

    scenarios = _sweep(machines, orders, overrides, plan, PlanSettings)
    _write(scenarios, scenario_path)
    winner = _best(scenarios)
    shown = winner
    note = ""
    if forced is not None:
        shown = _evaluate(machines, orders, overrides, forced, plan)
        note = (
            f"The flags requested {forced.rush_policy} / {forced.orientation_policy} / "
            f"density {forced.packing_density:g}. The lowest packed score in the table is "
            f"{winner.rush_policy} / {winner.orientation_policy} / density {winner.packing_density:g}."
        )
    lines = [
        _table(scenarios, winner),
        "",
        _hog_paragraph(machines, orders, scenarios),
        "",
    ]
    if note:
        lines.append(note)
        lines.append("")
    lines.append(shown.result_report)
    lines.append("")
    lines.append(_summary(machines, orders, overrides, shown))
    lines.append("")
    lines.append(f"Sweep rows written to {scenario_path.as_posix()}.")
    return "\n".join(lines)


def _sweep(machines, orders, overrides, plan, settings_type) -> list[Scenario]:
    found: list[Scenario] = []
    seen: set[tuple] = set()

    def add(settings) -> None:
        key = _key(settings)
        if key in seen:
            return
        seen.add(key)
        found.append(_evaluate(machines, orders, overrides, settings, plan))

    for rush in RUSH_POLICIES:
        for orientation in ORIENTATION_POLICIES:
            add(settings_type(rush_policy=rush, orientation_policy=orientation))
    winner = _best(found)
    base = settings_type(
        rush_policy=winner.rush_policy,
        orientation_policy=winner.orientation_policy,
        packing_density=winner.packing_density,
        cooldown_basis=winner.cooldown_basis,
        dye_pooling=winner.dye_pooling,
        use_alternatives=winner.use_alternatives,
    )
    if SLS_COOLDOWN_BASIS == "full":
        add(replace(base, cooldown_basis="excl_warmup"))
    else:
        add(replace(base, cooldown_basis="full"))
    for density in PACKING_DENSITIES:
        add(replace(base, packing_density=density))
    add(replace(base, dye_pooling="on"))
    add(replace(base, use_alternatives=True))
    return found


def _evaluate(machines, orders, overrides, settings, plan) -> Scenario:
    result = plan(machines, orders, overrides, settings)
    packed: PackResult = pack_orders(orders, result.builds, settings.dye_pooling)
    by_outcome = {item.order_id: item for item in packed.outcomes}
    ready_rows: list[tuple[str, float]] = []
    packed_rows: list[tuple[str, float]] = []
    ready_late: list[str] = []
    packed_late: list[str] = []
    for order in orders:
        outcome = by_outcome[order.order_id]
        if outcome.kind == "unscheduled" or outcome.parts_ready is None:
            continue
        ready_hours = hours_late(outcome.parts_ready, order.due)
        ready_rows.append((order.priority, ready_hours))
        packed_rows.append((order.priority, outcome.late_hours))
        if ready_hours > 1e-9:
            ready_late.append(order.order_id)
        if outcome.late_hours > 1e-9:
            packed_late.append(order.order_id)
    spill = sum(1 for build in result.builds if build.parts_ready is not None and build.parts_ready > HORIZON_END)
    print_n = sum(1 for item in packed.outcomes if item.kind == "print")
    labour_n = sum(1 for item in packed.outcomes if item.kind == "labour")
    return Scenario(
        rush_policy=settings.rush_policy,
        orientation_policy=settings.orientation_policy,
        cooldown_basis=settings.cooldown_basis,
        packing_density=settings.packing_density,
        dye_pooling=settings.dye_pooling,
        use_alternatives=settings.use_alternatives,
        ready_score=total_score(ready_rows),
        packed_score=total_score(packed_rows),
        late_ready=len(ready_late),
        late_packed=len(packed_late),
        print_limited=print_n,
        labour_limited=labour_n,
        spill_builds=spill,
        n_builds=len(result.builds),
        ready_late_ids=tuple(ready_late),
        packed_late_ids=tuple(packed_late),
        result_report=result.report,
        outcomes=packed.outcomes,
        builds=result.builds,
    )


def _best(scenarios: list[Scenario]) -> Scenario:
    return min(
        scenarios,
        key=lambda item: (
            item.packed_score,
            item.ready_score,
            item.rush_policy,
            item.orientation_policy,
            item.cooldown_basis,
            item.packing_density,
            item.dye_pooling,
            item.use_alternatives,
        ),
    )


def _key(settings) -> tuple:
    return (
        settings.rush_policy,
        settings.orientation_policy,
        settings.cooldown_basis,
        round(settings.packing_density, 5),
        settings.dye_pooling,
        settings.use_alternatives,
    )


def _write(scenarios: list[Scenario], path: Path) -> None:
    winner = _best(scenarios)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "rush_policy",
        "orientation_policy",
        "sls_cooldown_basis",
        "packing_density",
        "dye_pooling",
        "use_alternatives",
        "ready_score",
        "packed_score",
        "late_ready",
        "late_packed",
        "print_limited",
        "labour_limited",
        "spill_builds",
        "n_builds",
        "chosen",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for item in scenarios:
            writer.writerow(
                {
                    "rush_policy": item.rush_policy,
                    "orientation_policy": item.orientation_policy,
                    "sls_cooldown_basis": item.cooldown_basis,
                    "packing_density": f"{item.packing_density:.2f}",
                    "dye_pooling": item.dye_pooling,
                    "use_alternatives": str(item.use_alternatives).lower(),
                    "ready_score": f"{item.ready_score:.2f}",
                    "packed_score": f"{item.packed_score:.2f}",
                    "late_ready": item.late_ready,
                    "late_packed": item.late_packed,
                    "print_limited": item.print_limited,
                    "labour_limited": item.labour_limited,
                    "spill_builds": item.spill_builds,
                    "n_builds": item.n_builds,
                    "chosen": "yes" if item is winner else "no",
                }
            )


def _table(scenarios: list[Scenario], winner: Scenario) -> str:
    lines = [
        "Full-week weighted scores. Ready is parts-ready versus due "
        "(MJF ready = unload + 6 h). Packed is technician pack versus due.",
        "The default plan is the lowest packed score.",
        (
            f"{'':1} {'rush':<12} {'orient':<16} {'cool':<12} {'dens':>5} "
            f"{'dye':<4} {'alt':<5} {'ready':>10} {'packed':>10} {'late':>5} {'spill':>5}"
        ),
    ]
    for item in scenarios:
        mark = "*" if item is winner else " "
        lines.append(
            f"{mark} {item.rush_policy:<12} {item.orientation_policy:<16} {item.cooldown_basis:<12} "
            f"{item.packing_density:5.2f} {item.dye_pooling:<4} {str(item.use_alternatives).lower():<5} "
            f"{item.ready_score:10.2f} {item.packed_score:10.2f} {item.late_packed:5d} {item.spill_builds:5d}"
        )
    lines.append(
        f"Chosen: {winner.rush_policy}, {winner.orientation_policy}, cooldown {winner.cooldown_basis}, "
        f"density {winner.packing_density:.2f}, dye {winner.dye_pooling}, "
        f"alternatives {str(winner.use_alternatives).lower()}."
    )
    return "\n".join(lines)


def _hog_paragraph(machines, orders, scenarios: list[Scenario]) -> str:
    from printfloor.planner import PlanSettings, is_long_exclusive

    base = dict(
        orientation_policy="lowest_height",
        cooldown_basis=SLS_COOLDOWN_BASIS,
        packing_density=BED_PACK_FRACTION,
        dye_pooling="off",
        use_alternatives=False,
    )
    by_rush = {
        item.rush_policy: item
        for item in scenarios
        if item.orientation_policy == base["orientation_policy"]
        and item.cooldown_basis == base["cooldown_basis"]
        and abs(item.packing_density - float(base["packing_density"])) < 1e-9
        and item.dye_pooling == "off"
        and item.use_alternatives is False
    }
    hogs = [order.order_id for order in orders if is_long_exclusive(order, machines, PlanSettings())]
    hog_text = ", ".join(hogs) if hogs else "none"
    lines = [
        "Single-part hog: one part, one feasible machine, occupancy of at least 24 h. "
        f"On this floor that is {hog_text}.",
        "yield_long places that order after other work that can use its machine, and lets it be late.",
    ]
    held = by_rush.get("defer")
    released = by_rush.get("yield_long")
    if held is None or released is None:
        return "\n".join(lines)
    for label, left, right in (
        ("parts-ready", set(held.ready_late_ids), set(released.ready_late_ids)),
        ("packed", set(held.packed_late_ids), set(released.packed_late_ids)),
    ):
        hog_set = set(hogs)
        saved = sorted((left - hog_set) - (right - hog_set))
        added = sorted((right - hog_set) - (left - hog_set))
        lines.append(
            f"Against defer, on {label}: {len(saved)} other late orders become on time "
            f"({', '.join(saved) if saved else 'none'}). "
            f"{len(added)} other orders become late ({', '.join(added) if added else 'none'}). "
            f"defer score {held.ready_score if label == 'parts-ready' else held.packed_score:.2f}, "
            f"yield_long score {released.ready_score if label == 'parts-ready' else released.packed_score:.2f}."
        )
    return "\n".join(lines)


def _summary(machines, orders, overrides, shown: Scenario) -> str:
    late = [item for item in shown.outcomes if item.late_hours > 1e-9]
    print_n = sum(1 for item in late if item.kind == "print")
    labour_n = sum(1 for item in late if item.kind == "labour")
    unscheduled = [item.order_id for item in shown.outcomes if item.kind == "unscheduled"]
    idle = machine_idle_hours(machines, shown.builds, overrides)
    lines = [
        (
            f"After packing: {len(late)} of {len(orders) - len(unscheduled)} scheduled orders are late. "
            f"{print_n} are print-limited (parts are not ready in time, or the labour that must follow "
            f"still misses even with a free bench). {labour_n} are labour-limited (a free bench at "
            f"parts-ready would have made the due; the queue did not)."
        )
    ]
    if unscheduled:
        lines.append("Not scheduled, and not counted in the late total: " + ", ".join(unscheduled) + ".")
    gaps = [item.order_id for item in shown.outcomes if item.technician_gap]
    if gaps:
        lines.append(
            "Technician gap (parts ready after 17:00, due still that afternoon, pack misses): "
            + ", ".join(gaps)
            + "."
        )
    lines.append("Machine idle hours inside the week (Monday free time through Saturday 20:00):")
    for machine_id, hours in idle.items():
        lines.append(f"  {machine_id}  {hours:.1f} h")
    lines.append("Late orders:")
    if not late:
        lines.append("  none")
    for item in sorted(late, key=lambda row: (-row.late_hours, row.order_id)):
        lines.append(
            f"  {item.order_id}  {item.kind}  {item.late_hours:.2f} h  "
            f"ready {_clock(item.parts_ready)}  packed {_clock(item.packed_at)}  due {_clock(item.due)}"
        )
    return "\n".join(lines)


def _merged_hours(intervals: list[tuple[datetime, datetime]]) -> float:
    if not intervals:
        return 0.0
    ordered = sorted(intervals)
    total = 0.0
    start, end = ordered[0]
    for begin, finish in ordered[1:]:
        if begin <= end:
            if finish > end:
                end = finish
            continue
        total += (end - start).total_seconds() / 3600
        start, end = begin, finish
    total += (end - start).total_seconds() / 3600
    return total


def _clock(moment: datetime | None) -> str:
    if moment is None:
        return "-"
    return f"{moment:%Y-%m-%d %H:%M}"
