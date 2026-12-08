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
    LATE_HOUR_CAP,
    LATE_HOUR_CAPS,
    LATE_PENALTY_HOURS,
    LATE_TAIL_EPS,
    ORIENTATION_POLICIES,
    PACKING_DENSITIES,
    PLAN_START,
    PRIORITY_WEIGHTS,
    RUSH_POLICIES,
    SLS_COOLDOWN_BASIS,
    WEIGHT_PROFILES,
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


def lateness_score(
    priority: str,
    late_hours: float,
    late_penalty: float = LATE_PENALTY_HOURS,
    cap: float = LATE_HOUR_CAP,
    weights: dict[str, int] | None = None,
    eps: float = LATE_TAIL_EPS,
) -> float:
    """`weight * (penalty + min(h, cap) + eps * max(0, h - cap))` when late, else 0.

    The cap is one day. The slope after it is small, so 150 h late costs more
    than 30 h late, and still not enough to justify making another order late.
    """

    if late_hours <= 1e-9:
        return 0.0
    table = PRIORITY_WEIGHTS if weights is None else weights
    if priority not in table:
        raise ValueError(f"unknown priority {priority!r}")
    if cap <= 0:
        raise ValueError("late-hour cap must be positive")
    if eps < 0:
        raise ValueError("late tail slope must be >= 0")
    tail = max(0.0, late_hours - cap)
    return table[priority] * (late_penalty + min(late_hours, cap) + eps * tail)


def total_score(
    rows: list[tuple[str, float]] | tuple[tuple[str, float], ...],
    cap: float = LATE_HOUR_CAP,
    weights: dict[str, int] | None = None,
    eps: float = LATE_TAIL_EPS,
) -> float:
    """Sum of `lateness_score` over `(priority, late_hours)` rows."""

    return sum(
        lateness_score(priority, late_hours, cap=cap, weights=weights, eps=eps)
        for priority, late_hours in rows
    )


@dataclass(frozen=True)
class Scenario:
    rush_policy: str
    orientation_policy: str
    cooldown_basis: str
    packing_density: float
    dye_pooling: str
    use_alternatives: bool
    late_cap: float
    weight_profile: str
    role: str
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
    late_tail_eps: float = LATE_TAIL_EPS
    operators: int | None = None
    handling_minutes: int = 0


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
    from printfloor.report import write_outputs

    scenarios = _sweep(machines, orders, overrides, plan, PlanSettings)
    count = _best_count(scenarios)
    scored = _best_score(scenarios)
    seed = count
    if forced is not None and (forced.operators is not None or forced.handling_minutes > 0):
        seed = _evaluate(
            machines,
            orders,
            overrides,
            PlanSettings(
                rush_policy=count.rush_policy,
                orientation_policy=count.orientation_policy,
                packing_density=count.packing_density,
                cooldown_basis=count.cooldown_basis,
                use_alternatives=count.use_alternatives,
                dye_pooling=count.dye_pooling,
                operators=forced.operators,
                handling_minutes=forced.handling_minutes,
            ),
            plan,
        )
    published, late_before, late_after, reorder_note = _reorder(
        machines, orders, overrides, seed, plan, PlanSettings
    )
    published, search_note = _local_search(machines, orders, overrides, published, plan, PlanSettings)
    reorder_note = f"{reorder_note} {search_note}"
    _write(scenarios, scenario_path, count, scored, published)
    gap = technology_hours(machines, orders, published.builds, overrides, published.cooldown_basis)
    lines = [
        _comparison(count, scored),
        "",
        reorder_note,
        "",
        _table(scenarios, count, scored, published),
        "",
        _hours_text(gap),
        "",
        _hog_paragraph(machines, orders, scenarios),
        "",
    ]
    if forced is not None:
        lines.append(
            f"Flags requested {forced.rush_policy} / {forced.orientation_policy} / "
            f"density {forced.packing_density:g}. The printed schedule stays the fewest-late "
            f"README-legal plan ({count.rush_policy}, {count.orientation_policy}, density 0.35)."
        )
        lines.append("")
    lines.append(published.result_report)
    lines.append("")
    lines.append(_summary(machines, orders, overrides, published))
    lines.append("")
    lines.append(f"Sweep rows written to {scenario_path.as_posix()}.")
    text = "\n".join(lines)
    write_outputs(
        scenario_path.parent,
        machines,
        orders,
        overrides,
        published,
        scored,
        scenarios,
        gap,
        reorder_note,
        late_before,
        late_after,
    )
    return text


def _sweep(machines, orders, overrides, plan, settings_type) -> list[Scenario]:
    """Legal rows are 35%, cool-down full, alternatives off, dye off, cap 24, default weights.

    Density 0.30/0.40, the other cool-down, alternatives, dye, cap 48, and equal
    weights are sensitivity. They are printed and cannot become the plan.
    """

    found: list[Scenario] = []
    seen: set[tuple] = set()

    def add(settings, role: str = "eligible") -> None:
        key = _key(settings)
        if key in seen:
            return
        seen.add(key)
        found.append(_evaluate(machines, orders, overrides, settings, plan, role=role))

    for rush in RUSH_POLICIES:
        for orientation in ORIENTATION_POLICIES:
            add(
                settings_type(
                    rush_policy=rush,
                    orientation_policy=orientation,
                    packing_density=BED_PACK_FRACTION,
                    cooldown_basis=SLS_COOLDOWN_BASIS,
                    use_alternatives=False,
                    dye_pooling="off",
                )
            )
    count = _best_count(found)
    scored = _best_score(found)
    base = settings_type(
        rush_policy=count.rush_policy,
        orientation_policy=count.orientation_policy,
        packing_density=BED_PACK_FRACTION,
        cooldown_basis=SLS_COOLDOWN_BASIS,
        use_alternatives=False,
        dye_pooling="off",
    )
    for density in PACKING_DENSITIES:
        if abs(density - BED_PACK_FRACTION) > 1e-9:
            add(replace(base, packing_density=density), role="sensitivity")
    other_cool = "excl_warmup" if SLS_COOLDOWN_BASIS == "full" else "full"
    add(replace(base, cooldown_basis=other_cool), role="sensitivity")
    add(replace(base, dye_pooling="on"), role="sensitivity")
    add(replace(base, use_alternatives=True), role="sensitivity")
    add(replace(base, operators=1, handling_minutes=20), role="sensitivity")
    extras: list[Scenario] = []
    unique: list[Scenario] = []
    for item in (count, scored):
        if any(item is existing for existing in unique):
            continue
        unique.append(item)
    for item in unique:
        for cap in LATE_HOUR_CAPS:
            if abs(cap - LATE_HOUR_CAP) < 1e-9:
                continue
            extras.append(_rescore(item, cap, "default", "sensitivity"))
        extras.append(_rescore(item, LATE_HOUR_CAP, "equal", "sensitivity"))
        extras.append(_rescore(item, LATE_HOUR_CAP, "default", "sensitivity", eps=0.0))
    return found + extras


def _evaluate(
    machines,
    orders,
    overrides,
    settings,
    plan,
    role: str = "eligible",
    late_cap: float = LATE_HOUR_CAP,
    weight_profile: str = "default",
    eps: float = LATE_TAIL_EPS,
) -> Scenario:
    result = plan(machines, orders, overrides, settings)
    packed: PackResult = pack_orders(orders, result.builds, settings.dye_pooling)
    weights = WEIGHT_PROFILES[weight_profile]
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
        late_cap=late_cap,
        weight_profile=weight_profile,
        role=role,
        ready_score=total_score(ready_rows, cap=late_cap, weights=weights, eps=eps),
        packed_score=total_score(packed_rows, cap=late_cap, weights=weights, eps=eps),
        late_tail_eps=eps,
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
        operators=settings.operators,
        handling_minutes=settings.handling_minutes,
    )


def _legal(item: Scenario) -> bool:
    """README packing, the locked cool-down, and no customer-spec change."""

    return (
        item.role == "eligible"
        and abs(item.packing_density - BED_PACK_FRACTION) < 1e-9
        and item.cooldown_basis == SLS_COOLDOWN_BASIS
        and item.use_alternatives is False
        and item.dye_pooling == "off"
        and abs(item.late_cap - LATE_HOUR_CAP) < 1e-9
        and item.weight_profile == "default"
        and abs(item.late_tail_eps - LATE_TAIL_EPS) < 1e-9
        and item.operators is None
        and item.handling_minutes == 0
    )


def _tie(item: Scenario) -> tuple:
    return (
        item.rush_policy,
        item.orientation_policy,
        item.cooldown_basis,
        item.packing_density,
        item.dye_pooling,
        item.use_alternatives,
    )


def _best_score(scenarios: list[Scenario]) -> Scenario:
    legal = [item for item in scenarios if _legal(item)]
    if not legal:
        raise RuntimeError("no README-legal scenario")
    return min(legal, key=lambda item: (item.packed_score, item.late_packed, item.ready_score, _tie(item)))


def _best_count(scenarios: list[Scenario]) -> Scenario:
    legal = [item for item in scenarios if _legal(item)]
    if not legal:
        raise RuntimeError("no README-legal scenario")
    return min(legal, key=lambda item: (item.late_packed, item.packed_score, item.ready_score, _tie(item)))


def _rescore(
    scenario: Scenario,
    cap: float,
    profile: str,
    role: str,
    eps: float = LATE_TAIL_EPS,
) -> Scenario:
    weights = WEIGHT_PROFILES[profile]
    ready_rows: list[tuple[str, float]] = []
    packed_rows: list[tuple[str, float]] = []
    for item in scenario.outcomes:
        if item.kind == "unscheduled" or item.parts_ready is None:
            continue
        ready_rows.append((item.priority, hours_late(item.parts_ready, item.due)))
        packed_rows.append((item.priority, item.late_hours))
    return replace(
        scenario,
        late_cap=cap,
        weight_profile=profile,
        role=role,
        ready_score=total_score(ready_rows, cap=cap, weights=weights, eps=eps),
        packed_score=total_score(packed_rows, cap=cap, weights=weights, eps=eps),
        late_tail_eps=eps,
    )


def _key(settings) -> tuple:
    return (
        settings.rush_policy,
        settings.orientation_policy,
        settings.cooldown_basis,
        round(settings.packing_density, 5),
        settings.dye_pooling,
        settings.use_alternatives,
        settings.operators,
        settings.handling_minutes,
    )


def _mark(item: Scenario, count: Scenario, scored: Scenario) -> str:
    names: list[str] = []
    if item is count:
        names.append("count")
    if item is scored:
        names.append("score")
    return "+".join(names) if names else "no"


def _chosen_label(item: Scenario, count: Scenario, scored: Scenario) -> str:
    """Sweep marks stay on the sweep. `published` is the schedule after reorder and local search."""

    if item.role == "published":
        return "published"
    return _mark(item, count, scored)


def _write(
    scenarios: list[Scenario],
    path: Path,
    count: Scenario,
    scored: Scenario,
    published: Scenario,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "role",
        "rush_policy",
        "orientation_policy",
        "sls_cooldown_basis",
        "packing_density",
        "dye_pooling",
        "use_alternatives",
        "operators",
        "handling_minutes",
        "late_cap",
        "late_tail_eps",
        "weight_profile",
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
        stamped = replace(published, role="published")
        for item in (*scenarios, stamped):
            writer.writerow(
                {
                    "role": item.role,
                    "rush_policy": item.rush_policy,
                    "orientation_policy": item.orientation_policy,
                    "sls_cooldown_basis": item.cooldown_basis,
                    "packing_density": f"{item.packing_density:.2f}",
                    "dye_pooling": item.dye_pooling,
                    "use_alternatives": str(item.use_alternatives).lower(),
                    "operators": "" if item.operators is None else str(item.operators),
                    "handling_minutes": str(item.handling_minutes),
                    "late_cap": f"{item.late_cap:.0f}",
                    "late_tail_eps": f"{item.late_tail_eps:.2f}",
                    "weight_profile": item.weight_profile,
                    "ready_score": f"{item.ready_score:.2f}",
                    "packed_score": f"{item.packed_score:.2f}",
                    "late_ready": item.late_ready,
                    "late_packed": item.late_packed,
                    "print_limited": item.print_limited,
                    "labour_limited": item.labour_limited,
                    "spill_builds": item.spill_builds,
                    "n_builds": item.n_builds,
                    "chosen": _chosen_label(item, count, scored),
                }
            )


def _table(
    scenarios: list[Scenario],
    count: Scenario,
    scored: Scenario,
    published: Scenario | None = None,
) -> str:
    lines = [
        "Scores use weight x (1 h + min(late hours, 24 h) + 0.05 x hours past 24).",
        "Eligible rows are packing 0.35, cool-down full, alternatives off, dye off, slope 0.05.",
        "count+score is the sweep winner before reorder and local search. published is the schedule that is printed.",
        "Density 0.30 and 0.40, the other cool-down, dye, alternatives, cap 48, equal weights, and slope 0 are sensitivity. They are not the plan.",
        (
            f"{'':10} {'role':<11} {'rush':<12} {'orient':<16} {'cool':<12} {'dens':>5} "
            f"{'cap':>4} {'w':<7} {'packed':>10} {'late':>5}"
        ),
    ]
    shown = list(scenarios)
    if published is not None:
        shown.append(replace(published, role="published"))
    for item in shown:
        mark = _chosen_label(item, count, scored)
        lines.append(
            f"{mark:<10} {item.role:<11} {item.rush_policy:<12} {item.orientation_policy:<16} "
            f"{item.cooldown_basis:<12} {item.packing_density:5.2f} {item.late_cap:4.0f} "
            f"{item.weight_profile:<7} {item.packed_score:10.2f} {item.late_packed:5d}"
        )
    return "\n".join(lines)


def _comparison(count: Scenario, scored: Scenario) -> str:
    same = count is scored
    lines = [
        "Two plans, both inside the README (35% packing, cool-down full, alternatives off).",
        (
            f"Fewest late orders: {count.rush_policy}, {count.orientation_policy}, "
            f"late {count.late_packed}, capped score {count.packed_score:.2f}."
        ),
        (
            f"Lowest capped score: {scored.rush_policy}, {scored.orientation_policy}, "
            f"late {scored.late_packed}, capped score {scored.packed_score:.2f}."
        ),
    ]
    if same:
        lines.append("Both objectives pick the same schedule.")
    else:
        lines.append(
            "The schedule printed below is the fewest-late plan. "
            "The lower score is not used when it makes more orders late."
        )
    both = set(count.packed_late_ids) & set(scored.packed_late_ids)
    rushes: list[str] = []
    by_id = {item.order_id: item for item in count.outcomes}
    for order_id in sorted(both):
        item = by_id.get(order_id)
        if item is None or item.priority != "Rush":
            continue
        rushes.append(
            f"{order_id} due {_clock(item.due)}, packed {_clock(item.packed_at)}, "
            f"{item.late_hours:.1f} h late on the fewest-late plan"
        )
    if rushes:
        lines.append(
            "Rush orders late in both plans, so cutting their extra hours is not worth other customers: "
            + "; ".join(rushes)
            + "."
        )
    elif both:
        lines.append("Orders late in both plans: " + ", ".join(sorted(both)) + ".")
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


def _local_search(machines, orders, overrides, scenario: Scenario, plan, settings_type) -> tuple[Scenario, str]:
    """Try leading each order that is already past the cap. Keep a try when the score falls and the late count does not rise."""

    hopeless = [
        item.order_id
        for item in sorted(scenario.outcomes, key=lambda row: (-row.late_hours, row.order_id))
        if item.late_hours > LATE_HOUR_CAP + 1e-9
    ]
    before = scenario.late_packed
    current = scenario
    kept = 0
    moves: list[str] = []
    for order_id in hopeless:
        before_ids = set(current.packed_late_ids)
        before_score = current.packed_score
        settings = settings_type(
            rush_policy=current.rush_policy,
            orientation_policy=current.orientation_policy,
            packing_density=current.packing_density,
            cooldown_basis=current.cooldown_basis,
            use_alternatives=current.use_alternatives,
            dye_pooling=current.dye_pooling,
            lead_order_ids=frozenset({order_id}),
            operators=current.operators,
            handling_minutes=current.handling_minutes,
            force_lead=True,
        )
        trial = _evaluate(machines, orders, overrides, settings, plan)
        if trial.late_packed <= current.late_packed and trial.packed_score + 1e-6 < current.packed_score:
            after_ids = set(trial.packed_late_ids)
            became = sorted(after_ids - before_ids)
            saved = sorted(before_ids - after_ids)
            moves.append(
                f"led {order_id}: score {before_score:.2f} -> {trial.packed_score:.2f} "
                f"(down {before_score - trial.packed_score:.2f}); "
                f"newly late {', '.join(became) if became else 'none'}; "
                f"no longer late {', '.join(saved) if saved else 'none'}"
            )
            current = trial
            kept += 1
    detail = " ".join(moves) if moves else "No move was kept."
    note = (
        f"Local search tried leading each of {len(hopeless)} orders that are more than "
        f"{LATE_HOUR_CAP:.0f} h late. Accepted {kept}. Late count {before} then {current.late_packed}. "
        f"{detail}"
    )
    return current, note


def _reorder(machines, orders, overrides, scenario: Scenario, plan, settings_type) -> tuple[Scenario, int, int, str]:
    """Put orders that are late by at most one day ahead of the rest, and keep the result if fewer are late."""

    salvage = [
        item.order_id
        for item in scenario.outcomes
        if item.late_hours > 1e-9 and item.late_hours <= LATE_HOUR_CAP + 1e-9
    ]
    before = scenario.late_packed
    if not salvage:
        return (
            scenario,
            before,
            before,
            f"Reorder not run: no late order is inside the {LATE_HOUR_CAP:.0f} h cap, so there is nothing a swap of queue position can still save.",
        )
    settings = settings_type(
        rush_policy=scenario.rush_policy,
        orientation_policy=scenario.orientation_policy,
        packing_density=scenario.packing_density,
        cooldown_basis=scenario.cooldown_basis,
        use_alternatives=scenario.use_alternatives,
        dye_pooling=scenario.dye_pooling,
        lead_order_ids=frozenset(salvage),
        operators=scenario.operators,
        handling_minutes=scenario.handling_minutes,
    )
    second = _evaluate(machines, orders, overrides, settings, plan)
    if second.late_packed < before or (
        second.late_packed == before and second.packed_score + 1e-6 < scenario.packed_score
    ):
        note = (
            f"Reorder: scheduling the {len(salvage)} orders that are late by at most {LATE_HOUR_CAP:.0f} h "
            f"first cut the late count from {before} to {second.late_packed}."
        )
        return second, before, second.late_packed, note
    note = (
        f"Reorder: scheduling those {len(salvage)} orders first left the late count at {before}. "
        "The gap below is not something a one-pass reorder removes."
    )
    return scenario, before, before, note


@dataclass(frozen=True)
class TechHours:
    technology: str
    lower_bound: float
    actual_occupy: float
    print_span: float
    cool_down: float
    operator_wait: float
    changeover: float
    flexible: float
    past_due: float
    height_extra: float
    idle: float


def technology_hours(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    builds: tuple[Build, ...],
    overrides: Overrides,
    cooldown_basis: str = SLS_COOLDOWN_BASIS,
) -> tuple[TechHours, ...]:
    """Lower bound of work that cannot leave a technology, against hours the schedule actually spent.

    The bound is occupancy. For SLS that is print plus in-machine cool-down.
    MJF cools off the machine, so its bound is print time.
    """

    from printfloor.geometry import lowest_orientation
    from printfloor.planner import _feasible
    from printfloor.timing import changeover_minutes, minimum_occupancy_hours, occupancy_hours

    by_id = {order.order_id: order for order in orders}
    techs: list[str] = []
    for machine in machines:
        if machine.technology not in techs:
            techs.append(machine.technology)
    rows: list[TechHours] = []
    idle = machine_idle_hours(machines, builds, overrides)
    for technology in techs:
        of_tech = [machine for machine in machines if machine.technology == technology]
        lower = _trapped_hours(orders, machines, technology, _feasible, minimum_occupancy_hours, changeover_minutes)
        occupy = 0.0
        printing = 0.0
        cooling = 0.0
        waiting = 0.0
        change = 0.0
        flexible = 0.0
        past = 0.0
        extra = 0.0
        for build in builds:
            if build.technology != technology or build.start is None or build.unload is None:
                continue
            hours = (build.unload - build.start).total_seconds() / 3600
            occupy += hours
            printed, cool, wait = _split_occupy(build, cooldown_basis)
            printing += printed
            cooling += cool
            waiting += wait
            if build.changeover_start is not None and build.changeover_end is not None:
                change += (build.changeover_end - build.changeover_start).total_seconds() / 3600
            contents = [by_id[order_id] for order_id, _count in build.contents if order_id in by_id]
            if any(len({item.technology for item in _feasible(order, machines)}) > 1 for order in contents):
                flexible += hours
            if contents and all(order.due < PLAN_START for order in contents):
                past += hours
            if build.height_mm is not None and contents:
                lows = []
                machine = next(item for item in of_tech if item.machine_id == build.machine_id)
                for order in contents:
                    orient = lowest_orientation(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine)
                    if orient is not None:
                        lows.append(orient.height_mm)
                if lows:
                    need = max(lows)
                    gap = occupancy_hours(technology, build.height_mm) - occupancy_hours(technology, need)
                    if gap > 0:
                        extra += gap
        idle_hours = sum(idle.get(machine.machine_id, 0.0) for machine in of_tech)
        rows.append(
            TechHours(technology, lower, occupy, printing, cooling, waiting, change, flexible, past, extra, idle_hours)
        )
    return tuple(rows)


def _split_occupy(build: Build, cooldown_basis: str) -> tuple[float, float, float]:
    """Print, in-machine cool-down, and the wait until an operator can unload.

    SLS cool-down is inside the occupancy (2× print when the basis is full).
    MJF's 6 h cool is after unload, so it is not in these three numbers.
    """

    from datetime import timedelta

    from printfloor.timing import hours_to_minutes_up, occupancy_hours

    if build.start is None or build.print_end is None or build.unload is None:
        return 0.0, 0.0, 0.0
    printed = max(0.0, (build.print_end - build.start).total_seconds() / 3600)
    cool_end = build.print_end
    if build.technology == "SLS" and build.height_mm is not None:
        minutes = hours_to_minutes_up(occupancy_hours("SLS", build.height_mm, cooldown_basis))
        cool_end = build.start + timedelta(minutes=minutes)
        if cool_end < build.print_end:
            cool_end = build.print_end
    cool = max(0.0, (min(cool_end, build.unload) - build.print_end).total_seconds() / 3600)
    wait = max(0.0, (build.unload - cool_end).total_seconds() / 3600)
    return printed, cool, wait


def _trapped_hours(orders, machines, technology, feasible_fn, minimum_fn, changeover_fn) -> float:
    total = 0.0
    materials: set[str] = set()
    loaded: set[str] = set()
    tech_machines = [machine for machine in machines if machine.technology == technology]
    for machine in tech_machines:
        loaded.add(machine.material_loaded)
    for order in orders:
        if order.due < PLAN_START:
            continue
        feasible = feasible_fn(order, machines)
        techs = {machine.technology for machine in feasible}
        if techs != {technology}:
            continue
        hours = [minimum_fn(order, machine, "best_throughput") for machine in feasible]
        present = [item for item in hours if item is not None]
        if not present:
            continue
        total += min(present)
        materials.add(order.material)
    missing = materials - loaded
    if missing and tech_machines:
        best: float | None = None
        for material in missing:
            for machine in tech_machines:
                minutes = changeover_fn(machine, material)
                if minutes <= 0:
                    continue
                hours = minutes / 60
                if best is None or hours < best:
                    best = hours
        if best is not None:
            total += best
    return total


def _hours_text(rows: tuple[TechHours, ...]) -> str:
    lines = [
        "Machine-hours by technology. Lower bound = occupancy of work that cannot move,",
        "at best_throughput, past-due excluded, plus at most one changeover.",
        "For SLS, occupancy is print plus in-machine cool-down (2× print when the basis is full).",
        "MJF cools off the machine, so its lower bound is print time. The 6 h after unload is not in this table.",
        "Actual = print + in-machine cool-down + wait for an operator. Print is start to print-end.",
        "Cool = in-machine cool-down. Wait = the machine is held only until an operator can unload.",
        "Flexible = actual hours on a build that also holds an order which could run on another technology.",
        "Past-due = actual hours on builds whose every order was already due before Monday.",
        "Taller = occupancy above the tallest part's lowest face. best_throughput stands parts up on purpose.",
        "Idle = free hours inside the week. It is not included in Actual.",
        (
            f"{'tech':<6} {'lower':>8} {'actual':>8} {'print':>8} {'cool':>8} {'wait':>8} "
            f"{'change':>8} {'flex':>8} {'past':>8} {'taller':>8} {'idle':>8}"
        ),
    ]
    for row in rows:
        lines.append(
            f"{row.technology:<6} {row.lower_bound:8.1f} {row.actual_occupy:8.1f} {row.print_span:8.1f} "
            f"{row.cool_down:8.1f} {row.operator_wait:8.1f} {row.changeover:8.1f} {row.flexible:8.1f} "
            f"{row.past_due:8.1f} {row.height_extra:8.1f} {row.idle:8.1f}"
        )
    lines.append(
        "Actual exceeds the lower bound when the schedule also prints work that could have moved, "
        "a past-due order is still printed, a build is taller than its lowest face, or the machine waits "
        "for an operator. Cool-down is already inside the SLS lower bound, so it is not that gap. "
        "Idle does not explain it."
    )
    return "\n".join(lines)
