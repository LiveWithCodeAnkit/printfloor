"""Data-quality and feasibility findings. Nothing is dropped or rewritten.

Codes match AGENT_PLAN §3. Override ids that are not in the CSVs are an
extra error, UNKNOWN_OVERRIDE_ID. Messages name the rule in plain language.
"""

from __future__ import annotations

import math
from datetime import datetime

from printfloor.config import (
    BED_TECHS,
    HUGE_ORDER_QTY,
    PART_GAP_MM,
    PLAN_START,
    PLATFORM_TECHS,
    SLS_COOLDOWN_BASIS,
    TECHNICIAN_COUNT,
    TECHNICIAN_DAY_MINUTES,
    VOLUME_RATIO_WARN_BELOW,
)
from printfloor.geometry import (
    bed_build_heights,
    fitting_orientations,
    lowest_orientation,
    platform_capacity,
    single_part_exceeds_density,
)
from printfloor.models import Finding, Machine, Order, Overrides
from printfloor.timing import (
    build_occupancy_hours,
    changeover_minutes,
    earliest_alone_finish,
    estimate_labour,
    minimum_occupancy_hours,
    technician_minutes_available,
)

SEVERITY_RANK = {"error": 0, "warn": 1, "info": 2}


def validate(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
) -> tuple[Finding, ...]:
    """Run every check. The order list is not filtered."""

    findings: list[Finding] = []
    findings.extend(_unknown_override_ids(machines, orders, overrides))
    findings.extend(_duplicates(orders))
    for order in orders:
        findings.extend(_order_findings(order, machines, overrides))
    findings.extend(_overload_findings(machines, orders, overrides))
    findings.sort(key=lambda item: (SEVERITY_RANK[item.severity], item.code, item.order_id, item.message))
    return tuple(findings)


def render_findings(findings: tuple[Finding, ...] | list[Finding]) -> str:
    """A text table plus a count by code."""

    headers = ("severity", "code", "order", "message")
    rows = [
        (item.severity, item.code, item.order_id or "-", item.message)
        for item in findings
    ]
    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    lines = [_format_row(headers, widths), _format_row(tuple("-" * width for width in widths), widths)]
    lines.extend(_format_row(row, widths) for row in rows)
    counts: dict[str, int] = {}
    for item in findings:
        counts[item.code] = counts.get(item.code, 0) + 1
    summary = ", ".join(f"{code} {counts[code]}" for code in sorted(counts))
    lines.append("")
    lines.append(f"{len(findings)} findings. {summary}.")
    return "\n".join(lines)


def format_capacity_table(findings: tuple[Finding, ...] | list[Finding]) -> str:
    """SLA, DLP, MJF, SLS, and technicians, including rows that still fit."""

    wanted = ("SLA", "DLP", "MJF", "SLS", "TECH")
    rows = [item for item in findings if item.code in {"OVERLOAD", "CAPACITY"}]
    rows.sort(key=lambda item: wanted.index(item.order_id) if item.order_id in wanted else 99)
    if not rows:
        return ""
    lines = [
        "Capacity: longest indivisible build against the longest single-machine window. OK rows are included.",
    ]
    for item in rows:
        status = "OVERLOAD" if item.code == "OVERLOAD" else "OK"
        lines.append(f"{status:<8}  {item.order_id:<5}  {item.message}")
    return "\n".join(lines)


def _format_row(cells: tuple[str, ...], widths: list[int]) -> str:
    return "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(cells)).rstrip()


def _unknown_override_ids(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
) -> list[Finding]:
    machine_ids = {machine.machine_id for machine in machines}
    order_ids = {order.order_id for order in orders}
    findings: list[Finding] = []
    for machine_id in sorted(overrides.machine_initial):
        if machine_id not in machine_ids:
            findings.append(
                Finding(
                    machine_id,
                    "error",
                    "UNKNOWN_OVERRIDE_ID",
                    f"machine_initial.{machine_id} is not a machine_id in machines.csv.",
                )
            )
    for order_id in sorted(overrides.alternatives):
        if order_id not in order_ids:
            findings.append(
                Finding(
                    order_id,
                    "error",
                    "UNKNOWN_OVERRIDE_ID",
                    f"alternatives.{order_id} is not an order_id in orders.csv.",
                )
            )
    return findings


def _duplicates(orders: tuple[Order, ...]) -> list[Finding]:
    groups: dict[tuple, list[Order]] = {}
    for order in orders:
        key = (
            order.customer,
            order.part_name,
            order.bbox_x_mm,
            order.bbox_y_mm,
            order.bbox_z_mm,
            order.qty,
            order.due,
        )
        groups.setdefault(key, []).append(order)
    findings: list[Finding] = []
    for group in groups.values():
        if len(group) < 2:
            continue
        for order in group:
            others = ", ".join(sorted(other.order_id for other in group if other.order_id != order.order_id))
            findings.append(
                Finding(
                    order.order_id,
                    "warn",
                    "POSSIBLE_DUPLICATE",
                    (
                        f"Same customer, part, dimensions, quantity, and due as {others}. "
                        "Both orders are kept."
                    ),
                )
            )
    return findings


def _order_findings(
    order: Order,
    machines: tuple[Machine, ...],
    overrides: Overrides,
) -> list[Finding]:
    findings: list[Finding] = []
    if order.notes:
        findings.append(Finding(order.order_id, "info", "NOTE_PRESENT", f"Note: {order.notes}"))
    if order.due < PLAN_START:
        findings.append(
            Finding(
                order.order_id,
                "error",
                "PAST_DUE",
                f"Due { _clock(order.due) } is before the plan start { _clock(PLAN_START) }.",
            )
        )
    volume = _volume_finding(order)
    if volume is not None:
        findings.append(volume)

    stated = _feasible(order, machines, order.material, order.allowed_technology)
    mismatched = _mismatched_techs(order, machines)
    if mismatched and stated:
        supported = ", ".join(sorted({machine.technology for machine in stated}))
        findings.append(
            Finding(
                order.order_id,
                "warn",
                "MATERIAL_TECH_MISMATCH",
                (
                    f"Allowed technology {', '.join(mismatched)} has no machine that supports "
                    f"{order.material}. {supported} can."
                ),
            )
        )
    feasible = list(stated)
    used_alternative = False
    if overrides.use_alternatives and not feasible:
        for alternative in overrides.alternatives.get(order.order_id, ()):
            via_alt = _feasible(order, machines, alternative.material, (alternative.tech,))
            if via_alt:
                feasible = via_alt
                used_alternative = True
                findings.append(
                    Finding(
                        order.order_id,
                        "warn",
                        "ALTERNATIVE_USED",
                        (
                            f"No machine can run {order.material} on the allowed technologies. "
                            f"This run uses unconfirmed {alternative.tech} / {alternative.material}."
                        ),
                    )
                )
                break
    if not stated and not used_alternative:
        if not _any_allowed_machine_supports(order, machines):
            findings.append(
                Finding(
                    order.order_id,
                    "error",
                    "NO_MACHINE_MATERIAL",
                    f"No allowed machine supports {order.material}.",
                )
            )
        else:
            findings.append(
                Finding(
                    order.order_id,
                    "error",
                    "DOES_NOT_FIT",
                    "No allowed machine can hold one part in any of the 6 orientations.",
                )
            )
        findings.append(_huge_finding(order, feasible_techs=()))
        return [item for item in findings if item is not None]

    findings.append(_rotation_finding(order, feasible))
    findings.append(_one_per_build_finding(order, feasible))
    findings.append(_changeover_finding(order, feasible))
    findings.append(_huge_finding(order, feasible_techs=tuple(sorted({m.technology for m in feasible}))))
    cannot = _cannot_meet(order, feasible, overrides)
    if cannot is not None:
        findings.append(cannot)
    return [item for item in findings if item is not None]


def _feasible(
    order: Order,
    machines: tuple[Machine, ...],
    material: str,
    technologies: tuple[str, ...],
) -> list[Machine]:
    chosen: list[Machine] = []
    for machine in machines:
        if machine.technology not in technologies:
            continue
        if material not in machine.materials_supported:
            continue
        if not fitting_orientations(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine):
            continue
        chosen.append(machine)
    return chosen


def _any_allowed_machine_supports(order: Order, machines: tuple[Machine, ...]) -> bool:
    for machine in machines:
        if machine.technology not in order.allowed_technology:
            continue
        if order.material in machine.materials_supported:
            return True
    return False


def _mismatched_techs(order: Order, machines: tuple[Machine, ...]) -> tuple[str, ...]:
    missing: list[str] = []
    for technology in order.allowed_technology:
        of_tech = [machine for machine in machines if machine.technology == technology]
        if not any(order.material in machine.materials_supported for machine in of_tech):
            missing.append(technology)
    return tuple(missing)


def _volume_finding(order: Order) -> Finding | None:
    bbox_cm3 = order.bbox_x_mm * order.bbox_y_mm * order.bbox_z_mm / 1000
    if bbox_cm3 <= 0:
        return Finding(order.order_id, "info", "VOLUME_SANITY", "Bounding box has no volume.")
    ratio = order.part_volume_cm3 / bbox_cm3
    if order.part_volume_cm3 > bbox_cm3:
        return Finding(
            order.order_id,
            "info",
            "VOLUME_SANITY",
            (
                f"Part volume { _num(order.part_volume_cm3) } cm3 is larger than the bounding box "
                f"{ _num(bbox_cm3) } cm3."
            ),
        )
    if ratio < VOLUME_RATIO_WARN_BELOW:
        return Finding(
            order.order_id,
            "info",
            "VOLUME_SANITY",
            (
                f"Part volume is {ratio:.1%} of the bounding box "
                f"({ _num(order.part_volume_cm3) } cm3 vs { _num(bbox_cm3) } cm3). "
                "The box may be mostly empty, so a 35% bbox packing rule is conservative."
            ),
        )
    return None


def _rotation_finding(order: Order, feasible: list[Machine]) -> Finding | None:
    as_given = [
        machine
        for machine in feasible
        if any(
            item.as_given
            for item in fitting_orientations(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine)
        )
    ]
    if as_given or not feasible:
        return None
    posed = []
    for machine in feasible:
        chosen = lowest_orientation(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine)
        if chosen is None:
            continue
        extra = ""
        if single_part_exceeds_density(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine):
            extra = (
                f" One part is over 35% of the {machine.machine_id} envelope by bounding box, "
                "but it is still accepted because the axes fit."
            )
        posed.append(
            f"{machine.machine_id} with height { _num(chosen.height_mm) } mm (stated height "
            f"{ _num(order.bbox_z_mm) } mm does not fit).{extra}"
        )
    return Finding(
        order.order_id,
        "warn",
        "FITS_ONLY_ROTATED",
        "Fits only on another face: " + " ".join(posed),
    )


def _one_per_build_finding(order: Order, feasible: list[Machine]) -> Finding | None:
    if order.qty <= 1:
        return None
    if any(machine.technology in BED_TECHS for machine in feasible):
        return None
    platforms = [machine for machine in feasible if machine.technology in PLATFORM_TECHS]
    if not platforms:
        return None
    capacities: list[str] = []
    for machine in platforms:
        chosen = lowest_orientation(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine)
        if chosen is None:
            return None
        capacity = platform_capacity(
            chosen.footprint_x_mm,
            chosen.footprint_y_mm,
            machine.build_x_mm,
            machine.build_y_mm,
            PART_GAP_MM,
        )
        if capacity != 1:
            return None
        capacities.append(
            f"{machine.machine_id} ({ _num(chosen.footprint_x_mm) } x { _num(chosen.footprint_y_mm) } mm, "
            f"height { _num(chosen.height_mm) } mm)"
        )
    builds = order.qty
    return Finding(
        order.order_id,
        "warn",
        "FITS_ONE_PER_BUILD",
        (
            f"Under lowest_height, only one part fits on {', '.join(capacities)} with a { _num(PART_GAP_MM) } mm gap, "
            f"so quantity {order.qty} needs {builds} builds."
        ),
    )


def _changeover_finding(order: Order, feasible: list[Machine]) -> Finding | None:
    loaded = [machine for machine in feasible if machine.material_loaded == order.material]
    if loaded or not feasible:
        return None
    parts: list[str] = []
    for machine in feasible:
        minutes = changeover_minutes(machine, order.material)
        if minutes <= 0:
            return None
        parts.append(
            f"{machine.machine_id} is loaded with {machine.material_loaded} and needs "
            f"{_minutes(minutes)} before {order.material}"
        )
    return Finding(
        order.order_id,
        "warn",
        "NEEDS_CHANGEOVER",
        "Every feasible machine needs a material change. " + "; ".join(parts) + ".",
    )


def _huge_finding(order: Order, feasible_techs: tuple[str, ...]) -> Finding | None:
    techs = feasible_techs or tuple(tech for tech in order.allowed_technology if tech in PLATFORM_TECHS | BED_TECHS)
    if not techs:
        labour = None
    else:
        labour = min(estimate_labour(order, tech).total_minutes for tech in techs)
    qty_huge = order.qty > HUGE_ORDER_QTY
    labour_huge = labour is not None and labour > TECHNICIAN_DAY_MINUTES
    if not qty_huge and not labour_huge:
        return None
    reasons: list[str] = []
    if qty_huge:
        reasons.append(f"quantity {order.qty} is over {HUGE_ORDER_QTY}")
    if labour_huge and labour is not None:
        reasons.append(
            f"post-processing is {labour} technician-minutes, over one "
            f"{TECHNICIAN_DAY_MINUTES}-minute technician-day"
        )
    return Finding(
        order.order_id,
        "warn",
        "HUGE_ORDER",
        "Capacity risk: " + "; ".join(reasons) + ".",
    )


def _cannot_meet(
    order: Order,
    feasible: list[Machine],
    overrides: Overrides,
) -> Finding | None:
    if order.due < PLAN_START:
        return None
    finishes = []
    for machine in feasible:
        initial = overrides.machine_initial.get(machine.machine_id)
        if initial is None:
            continue
        heights = _build_heights(order, machine)
        if not heights:
            continue
        finishes.append(
            earliest_alone_finish(
                order,
                machine,
                initial,
                build_heights_mm=heights,
                basis=SLS_COOLDOWN_BASIS,
            )
        )
    if not finishes:
        return None
    best = min(finishes, key=lambda item: (item.packed_at, item.machine_id))
    if best.packed_at <= order.due:
        return None
    return Finding(
        order.order_id,
        "error",
        "CANNOT_MEET_DUE",
        (
            f"Alone on {best.machine_id}, with no queue, the earliest packed time is "
            f"{ _clock(best.packed_at) }, after due { _clock(order.due) }. "
            f"{best.builds} build(s), height { _num(best.height_mm) } mm, print "
            f"{best.print_hours:.2f} h, machine occupied {best.occupancy_hours:.2f} h."
            f"{_basis_note(best.technology)}"
        ),
    )


def _build_heights(order: Order, machine: Machine) -> tuple[float, ...] | None:
    if machine.technology in PLATFORM_TECHS:
        chosen = lowest_orientation(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine)
        if chosen is None:
            return None
        capacity = platform_capacity(
            chosen.footprint_x_mm,
            chosen.footprint_y_mm,
            machine.build_x_mm,
            machine.build_y_mm,
        )
        if capacity < 1:
            return None
        count = math.ceil(order.qty / capacity)
        return tuple(chosen.height_mm for _ in range(count))
    if machine.technology in BED_TECHS:
        return bed_build_heights(
            order.bbox_x_mm,
            order.bbox_y_mm,
            order.bbox_z_mm,
            order.qty,
            machine,
        )
    return None


def _overload_findings(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
) -> list[Finding]:
    """One row per technology, plus technicians. OK rows are kept.

    A build cannot be split across machines, so the headline is the longest
    indivisible build against the longest single-machine window. The pooled
    sum is the second clause. Past-due orders are omitted.
    """

    cohort_all: list[tuple[Order, list[Machine]]] = []
    for order in orders:
        feasible = _feasible(order, machines, order.material, order.allowed_technology)
        if not feasible or order.due < PLAN_START:
            continue
        cohort_all.append((order, feasible))
    if not cohort_all:
        return []
    present = {machine.technology for machine in machines}
    labels = [tech for tech in ("SLA", "DLP", "MJF", "SLS") if tech in present]
    due_dates = sorted({order.due for order, _ in cohort_all})
    findings: list[Finding] = []
    for label in labels:
        chosen = _tightest_machine_row(label, machines, cohort_all, due_dates, overrides)
        if chosen is not None:
            findings.append(chosen)
    chosen_labour = _tightest_labour_row(cohort_all, due_dates)
    if chosen_labour is not None:
        findings.append(chosen_labour)
    return findings


def _tightest_machine_row(
    label: str,
    machines: tuple[Machine, ...],
    cohort_all: list[tuple[Order, list[Machine]]],
    due_dates: list[datetime],
    overrides: Overrides,
) -> Finding | None:
    chosen: Finding | None = None
    chosen_short = -1.0
    chosen_due: datetime | None = None
    for due in due_dates:
        cohort = [(order, feasible) for order, feasible in cohort_all if order.due <= due]
        required = _trapped_machine_hours(cohort, frozenset({label}))
        available = _tech_hours_available(machines, label, due, overrides)
        indivisible, window, window_on, covers = _indivisible_vs_window(
            label, machines, cohort, due, overrides
        )
        short = 0.0
        if not covers:
            short += max(0.0, indivisible - window)
            if indivisible <= window:
                short += 1.0
        if required > available + 1e-6:
            short += required - available
        candidate = _machine_capacity_finding(
            label, due, indivisible, window, window_on, covers, required, available
        )
        if chosen is None or chosen_due is None:
            chosen, chosen_short, chosen_due = candidate, short, due
            continue
        if short > chosen_short + 1e-9:
            chosen, chosen_short, chosen_due = candidate, short, due
        elif short <= 1e-9 and chosen_short <= 1e-9 and due > chosen_due:
            chosen, chosen_due = candidate, due
    return chosen


def _machine_capacity_finding(
    label: str,
    due: datetime,
    indivisible: float,
    window: float,
    window_on: str,
    covers: bool,
    required: float,
    available: float,
) -> Finding:
    overloaded = (not covers) or required > available + 1e-6
    if indivisible <= 1e-9:
        head = (
            f"By {_clock(due)}, {label}: no indivisible build is trapped here. "
            f"The longest single-machine window is {_num(window)} h on {window_on}."
        )
    else:
        if covers:
            gap = "fits"
        elif indivisible > window + 1e-9:
            gap = f"short {_num(indivisible - window)}"
        else:
            gap = "does not fit on the machine that has that window"
        cover = (
            "That build fits inside a single machine's window."
            if covers
            else "No single machine's window covers that build before the due time."
        )
        head = (
            f"By {_clock(due)}, {label}: longest indivisible build is {_num(indivisible)} h "
            f"and the longest single-machine window is {_num(window)} h on {window_on} ({gap}). "
            f"{cover}"
        )
    pool = "fits" if required <= available + 1e-6 else f"short {_num(required - available)}"
    message = (
        f"{head} Pooled work that cannot move off {label} needs {_num(required)} machine-hours "
        f"against {_num(available)} machine-hours ({pool}). "
        "Hours use best_throughput on SLA/DLP, geometric height for a one-part powder build, "
        f"and SLS cool-down basis {SLS_COOLDOWN_BASIS}. "
        "At most one changeover is counted in the pooled total. Past-due orders are excluded."
    )
    return Finding(label, "warn" if overloaded else "info", "OVERLOAD" if overloaded else "CAPACITY", message)


def _indivisible_vs_window(
    label: str,
    machines: tuple[Machine, ...],
    cohort: list[tuple[Order, list[Machine]]],
    due: datetime,
    overrides: Overrides,
) -> tuple[float, float, str, bool]:
    """Longest trapped build, the widest one-machine window, and whether each build fits some window."""

    of_tech = [machine for machine in machines if machine.technology == label]
    if not of_tech:
        return 0.0, 0.0, "none", True
    windows = [(machine, _window_hours(machine, due, overrides)) for machine in of_tech]
    window_machine, window = max(windows, key=lambda item: (item[1], item[0].machine_id))
    indivisible = 0.0
    covers = True
    trapped = False
    for order, feasible in cohort:
        techs = {machine.technology for machine in feasible}
        if techs != {label}:
            continue
        trapped = True
        best_long: float | None = None
        best_gap: float | None = None
        for machine in feasible:
            if machine.technology != label:
                continue
            hours = build_occupancy_hours(order, machine, "best_throughput")
            if not hours:
                continue
            longest = max(hours)
            gap = longest - _window_hours(machine, due, overrides)
            if best_long is None or longest < best_long:
                best_long = longest
            if best_gap is None or gap < best_gap:
                best_gap = gap
        if best_long is None or best_gap is None:
            covers = False
            continue
        indivisible = max(indivisible, best_long)
        if best_gap > 1e-6:
            covers = False
    if not trapped:
        covers = True
        indivisible = 0.0
    return indivisible, window, window_machine.machine_id, covers


def _window_hours(machine: Machine, due: datetime, overrides: Overrides) -> float:
    initial = overrides.machine_initial.get(machine.machine_id)
    if initial is None or due <= initial.free_at:
        return 0.0
    return (due - initial.free_at).total_seconds() / 3600


def _tightest_labour_row(
    cohort_all: list[tuple[Order, list[Machine]]],
    due_dates: list[datetime],
) -> Finding | None:
    chosen: Finding | None = None
    chosen_short = -1.0
    chosen_due: datetime | None = None
    for due in due_dates:
        cohort = [(order, feasible) for order, feasible in cohort_all if order.due <= due]
        labour_minutes = 0
        for order, feasible in cohort:
            techs = {machine.technology for machine in feasible}
            labour_minutes += min(estimate_labour(order, tech).total_minutes for tech in techs)
        available_minutes = technician_minutes_available(due) * TECHNICIAN_COUNT
        short = max(0.0, (labour_minutes - available_minutes) / 60)
        overloaded = labour_minutes > available_minutes
        pool = "fits" if not overloaded else f"short {_num(short)}"
        message = (
            f"By {_clock(due)}, technicians: post-processing needs {_num(labour_minutes / 60)} "
            f"technician-hours and {TECHNICIAN_COUNT} technicians have {_num(available_minutes / 60)} "
            f"before 17:00 ({pool}). This row is people, not a machine window. "
            "Past-due orders are excluded."
        )
        candidate = Finding("TECH", "warn" if overloaded else "info", "OVERLOAD" if overloaded else "CAPACITY", message)
        if chosen is None or chosen_due is None:
            chosen, chosen_short, chosen_due = candidate, short, due
            continue
        if short > chosen_short + 1e-9:
            chosen, chosen_short, chosen_due = candidate, short, due
        elif short <= 1e-9 and chosen_short <= 1e-9 and due > chosen_due:
            chosen, chosen_due = candidate, due
    return chosen


def _trapped_machine_hours(
    cohort: list[tuple[Order, list[Machine]]],
    subset: frozenset[str],
) -> float:
    total = 0.0
    trapped: list[tuple[Order, list[Machine]]] = []
    for order, feasible in cohort:
        techs = {machine.technology for machine in feasible}
        if not techs or not techs <= subset:
            continue
        options: list[float] = []
        for tech in techs:
            hours = [
                minimum_occupancy_hours(order, machine, "best_throughput")
                for machine in feasible
                if machine.technology == tech
            ]
            present = [item for item in hours if item is not None]
            if present:
                options.append(min(present))
        if not options:
            continue
        total += min(options)
        trapped.append((order, feasible))
    for tech in subset:
        total += _single_changeover_hours(trapped, tech)
    return total


def _single_changeover_hours(
    trapped: list[tuple[Order, list[Machine]]],
    technology: str,
) -> float:
    """One swap if a trapped order needs a material that tech does not have loaded."""

    materials: set[str] = set()
    machines_by_id: dict[str, Machine] = {}
    for order, feasible in trapped:
        of_tech = [machine for machine in feasible if machine.technology == technology]
        if not of_tech:
            continue
        materials.add(order.material)
        for machine in of_tech:
            machines_by_id[machine.machine_id] = machine
    if not materials or not machines_by_id:
        return 0.0
    loaded = {machine.material_loaded for machine in machines_by_id.values()}
    missing = materials - loaded
    if not missing:
        return 0.0
    best: float | None = None
    for material in missing:
        for machine in machines_by_id.values():
            minutes = changeover_minutes(machine, material)
            if minutes <= 0:
                continue
            hours = minutes / 60
            if best is None or hours < best:
                best = hours
    if best is None:
        return 0.0
    return best


def _tech_hours_available(
    machines: tuple[Machine, ...],
    technology: str,
    due: datetime,
    overrides: Overrides,
) -> float:
    total = 0.0
    for machine in machines:
        if machine.technology != technology:
            continue
        initial = overrides.machine_initial.get(machine.machine_id)
        if initial is None or due <= initial.free_at:
            continue
        total += (due - initial.free_at).total_seconds() / 3600
    return total


def _basis_note(technology: str) -> str:
    if technology != "SLS":
        return ""
    return f" SLS cool-down basis is {SLS_COOLDOWN_BASIS}."


def _clock(moment: datetime) -> str:
    return f"{moment:%Y-%m-%d %H:%M}"


def _num(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _minutes(minutes: int) -> str:
    if minutes % 60 == 0:
        hours = minutes // 60
        unit = "hour" if hours == 1 else "hours"
        return f"{hours} {unit}"
    return f"{minutes} min"
