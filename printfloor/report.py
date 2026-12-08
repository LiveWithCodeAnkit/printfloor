"""Write the files a reviewer can open without reading the log.

`out/` gets the tables, the gantt, `summary.md`, and `recommendations.md`.
The committed copy of a finished run lives in `sample_output/`.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

from printfloor.config import HORIZON_END, PLAN_START
from printfloor.models import Build, Machine, Order, Overrides
from printfloor.postproc import pack_orders
from printfloor.scoring import Scenario, TechHours, _hours_text
from printfloor.validate import validate


def write_outputs(
    out_dir: Path,
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
    published: Scenario,
    scored: Scenario,
    scenarios: list[Scenario],
    gap: tuple[TechHours, ...],
    reorder_note: str,
    late_before: int,
    late_after: int,
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    packed = pack_orders(orders, published.builds, published.dye_pooling)
    by_outcome = {item.order_id: item for item in packed.outcomes}
    _builds_csv(out_dir / "builds.csv", published.builds)
    _orders_csv(out_dir / "orders.csv", orders, published.builds, by_outcome, machines)
    _postproc_csv(out_dir / "postproc.csv", packed.tasks)
    _findings_csv(out_dir / "findings.csv", machines, orders, overrides)
    _schedule_json(out_dir / "schedule.json", published, by_outcome)
    _gantt(out_dir / "gantt.png", machines, published.builds, packed.tasks, by_outcome)
    summary = _summary_md(published, scored, gap, reorder_note, late_before, late_after, by_outcome)
    (out_dir / "summary.md").write_text(summary, encoding="utf-8")
    note = _recommendations(
        machines,
        orders,
        overrides,
        published,
        scored,
        scenarios,
        gap,
        reorder_note,
        by_outcome,
        published.builds,
    )
    (out_dir / "recommendations.md").write_text(note, encoding="utf-8")


def _builds_csv(path: Path, builds: tuple[Build, ...]) -> None:
    fields = [
        "build_id",
        "machine",
        "tech",
        "material",
        "changeover_start",
        "changeover_end",
        "start",
        "print_end",
        "unload",
        "parts_ready",
        "H_mm",
        "fill_%",
        "n_parts",
        "contents",
        "reason",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for build in builds:
            parts = sum(count for _order_id, count in build.contents)
            writer.writerow(
                {
                    "build_id": build.build_id,
                    "machine": build.machine_id,
                    "tech": build.technology,
                    "material": build.material,
                    "changeover_start": _iso(build.changeover_start),
                    "changeover_end": _iso(build.changeover_end),
                    "start": _iso(build.start),
                    "print_end": _iso(build.print_end),
                    "unload": _iso(build.unload),
                    "parts_ready": _iso(build.parts_ready),
                    "H_mm": "" if build.height_mm is None else f"{build.height_mm:.0f}",
                    "fill_%": "" if build.fill_ratio is None else f"{100 * build.fill_ratio:.1f}",
                    "n_parts": parts,
                    "contents": "; ".join(f"{order_id}:{count}" for order_id, count in build.contents),
                    "reason": build.reason,
                }
            )


def print_limited_reason(technologies: set[str]) -> str:
    """Say which cool-down, if any, sits in the print. SLA and DLP have none."""

    sls = "SLS" in technologies
    mjf = "MJF" in technologies
    if sls and mjf:
        return (
            "Parts were not ready in time. SLS cool-down is inside the machine; "
            "MJF cooling is 6 hours after unload."
        )
    if sls:
        return "Parts were not ready in time. SLS cool-down is inside the machine occupancy."
    if mjf:
        return "Parts were not ready in time. MJF cooling is 6 hours after unload."
    return "Parts were not ready in time."


def unscheduled_reason(order: Order, machines: tuple[Machine, ...]) -> str:
    """Name a missing material only when no allowed machine lists that material."""

    compatible = [
        machine
        for machine in machines
        if machine.technology in order.allowed_technology and order.material in machine.materials_supported
    ]
    if not compatible:
        return "No machine can run this material."
    return "No allowed machine can hold one part."


def _orders_csv(path: Path, orders, builds, by_outcome, machines: tuple[Machine, ...]) -> None:
    fields = [
        "order_id",
        "customer",
        "priority",
        "due",
        "packed_at",
        "late?",
        "hours_late",
        "ships_on",
        "builds_used",
        "bottleneck",
        "reason",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for order in orders:
            item = by_outcome[order.order_id]
            used = [build.build_id for build in builds if any(oid == order.order_id for oid, _c in build.contents)]
            if item.kind == "unscheduled":
                bottleneck = "data"
                reason = unscheduled_reason(order, machines)
            elif item.kind == "on_time":
                bottleneck = "none"
                reason = "Packed by the due time."
            elif item.kind == "labour":
                bottleneck = "labour"
                reason = "Parts were ready in time for a free bench. The technician queue missed the due time."
            else:
                bottleneck = "print"
                technologies = {
                    build.technology
                    for build in builds
                    if any(order_id == order.order_id for order_id, _count in build.contents)
                }
                reason = print_limited_reason(technologies)
            writer.writerow(
                {
                    "order_id": order.order_id,
                    "customer": order.customer,
                    "priority": order.priority,
                    "due": _iso(order.due),
                    "packed_at": _iso(item.packed_at),
                    "late?": "yes" if item.late_hours > 1e-9 else "no",
                    "hours_late": f"{item.late_hours:.2f}",
                    "ships_on": _iso(item.ships_on),
                    "builds_used": " ".join(used),
                    "bottleneck": bottleneck,
                    "reason": reason,
                }
            )


def _postproc_csv(path: Path, tasks) -> None:
    fields = ["technician", "start", "end", "order", "step", "parts", "minutes"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for task in tasks:
            writer.writerow(
                {
                    "technician": task.technician_id,
                    "start": _iso(task.start),
                    "end": _iso(task.end),
                    "order": task.order_id,
                    "step": task.step,
                    "parts": task.parts,
                    "minutes": task.minutes,
                }
            )


def _findings_csv(path: Path, machines, orders, overrides) -> None:
    fields = ["order_id", "severity", "code", "message"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for finding in validate(machines, orders, overrides):
            writer.writerow(
                {
                    "order_id": finding.order_id,
                    "severity": finding.severity,
                    "code": finding.code,
                    "message": finding.message,
                }
            )


def _schedule_json(path: Path, published: Scenario, by_outcome) -> None:
    payload = {
        "settings": {
            "rush_policy": published.rush_policy,
            "orientation_policy": published.orientation_policy,
            "packing_density": published.packing_density,
            "cooldown_basis": published.cooldown_basis,
            "use_alternatives": published.use_alternatives,
            "dye_pooling": published.dye_pooling,
            "operators": published.operators,
            "handling_minutes": published.handling_minutes,
        },
        "builds": [
            {
                "build_id": build.build_id,
                "machine_id": build.machine_id,
                "technology": build.technology,
                "material": build.material,
                "contents": [list(pair) for pair in build.contents],
                "reason": build.reason,
                "height_mm": build.height_mm,
                "changeover_start": _iso(build.changeover_start),
                "changeover_end": _iso(build.changeover_end),
                "start": _iso(build.start),
                "print_end": _iso(build.print_end),
                "unload": _iso(build.unload),
                "parts_ready": _iso(build.parts_ready),
            }
            for build in published.builds
        ],
        "orders": [
            {
                "order_id": item.order_id,
                "priority": item.priority,
                "due": _iso(item.due),
                "packed_at": _iso(item.packed_at),
                "late_hours": item.late_hours,
                "kind": item.kind,
            }
            for item in by_outcome.values()
        ],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _gantt(path: Path, machines, builds, tasks, by_outcome) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    late_ids = {item.order_id for item in by_outcome.values() if item.late_hours > 1e-9}
    rows: list[str] = [machine.machine_id for machine in machines]
    tech_ids = sorted({task.technician_id for task in tasks})
    rows.extend(tech_ids)
    origin = PLAN_START
    end = HORIZON_END
    for build in builds:
        if build.parts_ready and build.parts_ready > end:
            end = build.parts_ready
    for task in tasks:
        if task.end > end:
            end = task.end
    fig_h = max(4.0, 0.45 * len(rows) + 1.2)
    fig, ax = plt.subplots(figsize=(12, fig_h))
    for index, row in enumerate(rows):
        for build in builds:
            if build.machine_id != row or build.start is None or build.unload is None:
                continue
            late = any(order_id in late_ids for order_id, _count in build.contents)
            if build.changeover_start and build.changeover_end:
                _bar(ax, index, origin, build.changeover_start, build.changeover_end, "#b0b0b0")
            _bar(ax, index, origin, build.start, build.unload, "#c0392b" if late else "#2c6eaa")
            if build.parts_ready and build.parts_ready > build.unload:
                _bar(ax, index, origin, build.unload, build.parts_ready, "#f5d76e")
        for task in tasks:
            if task.technician_id != row:
                continue
            ids = task.order_id.split(",")
            late = any(order_id in late_ids for order_id in ids)
            _bar(ax, index, origin, task.start, task.end, "#c0392b" if late else "#1e8449")
    horizon = (HORIZON_END - origin).total_seconds() / 3600
    ax.axvline(horizon, color="black", linewidth=0.8, linestyle="--")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(rows)
    ax.set_xlabel("Hours from Monday 08:00")
    ax.set_xlim(0, (end - origin).total_seconds() / 3600 + 1)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.invert_yaxis()
    ax.set_title("Red bars hold a late order. Grey is changeover. Yellow is off-machine cooling. Dashed line is Saturday 20:00.")
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def _bar(ax, index: int, origin: datetime, start: datetime, end: datetime, color: str) -> None:
    left = (start - origin).total_seconds() / 3600
    width = (end - start).total_seconds() / 3600
    if width <= 0:
        return
    ax.barh(index, width, left=left, height=0.6, color=color, align="center")


def _summary_md(published, scored, gap, reorder_note, late_before, late_after, by_outcome) -> str:
    late = [item for item in by_outcome.values() if item.late_hours > 1e-9]
    on_time = [item for item in by_outcome.values() if item.kind == "on_time"]
    data = [item.order_id for item in by_outcome.values() if item.kind == "unscheduled"]
    lines = [
        "# Week of 11 January 2027",
        "",
        f"Printed schedule: fewest late orders, {published.rush_policy}, {published.orientation_policy}, density {published.packing_density:.2f}, cool-down {published.cooldown_basis}.",
        f"On time: {len(on_time)}. Late: {len(late)}. Not scheduled (no machine for the material): {', '.join(data) if data else 'none'}.",
        reorder_note,
        f"Late count before the reorder: {late_before}. The reorder reached {late_after}. The printed schedule has {len(late)} late orders.",
        "",
        f"Lowest capped score among the same README settings: {scored.rush_policy}, {scored.orientation_policy}, late {scored.late_packed}, score {scored.packed_score:.2f}.",
        "Each late order scores weight × (1 h + min(late hours, 24 h) + 0.05 × hours past 24). Density 0.40 is not eligible.",
        "Powder machines are carrying about one and a half weeks more work than this week holds. On the chart, SLS-1, SLS-2, and MJF-1 run on time through Friday morning and are late after that.",
        "fill_% on a powder build is bounding-box volume / (build height × bed area). The README 35% is that number when a build holds two or more parts. A platform build's fill_% is footprint area / platform area.",
        "",
        _hours_text(gap),
        "",
        "Late orders on the printed schedule:",
    ]
    for item in sorted(late, key=lambda row: (row.due, -row.late_hours, row.order_id)):
        lines.append(f"- {item.order_id} {item.priority} {item.late_hours:.1f} h, packed {_iso(item.packed_at)}, {item.kind}")
    return "\n".join(lines) + "\n"


def _recommendations(
    machines, orders, overrides, published, scored, scenarios, gap, reorder_note, by_outcome, builds
) -> str:
    by_order = {order.order_id: order for order in orders}
    both = set(published.packed_late_ids) & set(scored.packed_late_ids)
    rush_both = []
    for order_id in sorted(both):
        item = by_outcome.get(order_id)
        if item and item.priority == "Rush":
            rush_both.append(order_id)
    lines = [
        "# What to tell the manager",
        "",
        "The printed schedule is the one with the fewest late orders, inside the README: packing 35%, SLS cool-down equal to the full print, and no customer substitution.",
        f"It is `{published.rush_policy}` with `{published.orientation_policy}`. Late orders: {published.late_packed}. Capped score: {published.packed_score:.2f}.",
        f"The lowest capped score in that same legal set is `{scored.rush_policy}` / `{scored.orientation_policy}`, late {scored.late_packed}, score {scored.packed_score:.2f}.",
        "Past 24 h the score still rises, at 0.05 per hour times the weight. That is too small to justify making another order late. It is large enough that 150 h late costs more than 30 h late.",
        reorder_note,
        "",
    ]
    if rush_both:
        bits = []
        for order_id in rush_both:
            item = by_outcome[order_id]
            bits.append(f"{order_id} is due {_iso(item.due)} and packed {_iso(item.packed_at)} ({item.late_hours:.1f} h late) on this schedule, and it is also late on the lowest-score plan")
        lines.append("Already late in both plans: " + "; ".join(bits) + ". Do not spend other customers to shave hours off these.")
        lines.append("")
    lines.append("## Call today")
    lines.append("")
    lines.append("| Order | Customer | Priority | Tell them |")
    lines.append("|---|---|---|---|")
    today = []
    later = []
    for item in by_outcome.values():
        if item.late_hours <= 1e-9 or item.packed_at is None:
            continue
        order = by_order[item.order_id]
        say = f"Packed {_iso(item.packed_at)}, {item.late_hours:.1f} h after {_iso(item.due)}."
        row = (item.due, item.order_id, order.customer, item.priority, say)
        if item.priority == "Rush" or item.due <= PLAN_START or item.due.date() == PLAN_START.date():
            today.append(row)
        else:
            later.append(row)
    if not today:
        lines.append("| — | — | — | No Rush or Monday-due order is late. |")
    for _due, order_id, customer, priority, say in sorted(today):
        lines.append(f"| {order_id} | {customer} | {priority} | {say} |")
    lines.append("")
    lines.append("## Call this week")
    lines.append("")
    lines.append("| Order | Customer | Priority | Tell them |")
    lines.append("|---|---|---|---|")
    for _due, order_id, customer, priority, say in sorted(later):
        lines.append(f"| {order_id} | {customer} | {priority} | {say} |")
    lines.append("")
    lines.append("## Overtime and outsourcing")
    lines.append("")
    labour = sum(1 for item in by_outcome.values() if item.kind == "labour")
    if labour == 0:
        lines.append("Technician overtime after 17:00 does not save these late orders. They are print-limited: the parts are not ready by the due time, cooling included. A longer technician day only helps an order the bench itself made late.")
    else:
        lines.append(f"{labour} orders are labour-limited. An extra technician-hour after 17:00 can move those, and only those.")
    lines.extend(_outsource_lines(orders, builds, by_outcome))
    lines.append("")
    lines.append(
        "fill_% in builds.csv is not the full-machine envelope. On a powder build it is bounding-box "
        "volume divided by that build's height times the bed area, written as a percent. The README "
        "35% is this number for a build of two or more parts. A single part may sit above or below 35. "
        "On a platform build it is footprint area divided by the platform area, which is a different ratio."
    )
    lines.append("")
    from printfloor.what_if import removal_lines

    lines.extend(removal_lines(machines, orders, overrides, published, by_outcome.values()))
    lines.append("")
    lines.append("## Questions that move the plan")
    lines.append("")
    lines.extend(_question_lines(scenarios, published))
    lines.append("")
    lines.append("## Hours, so the 219-versus-129 question has a place to live")
    lines.append("")
    lines.append(_hours_text(gap))
    lines.append("")
    return "\n".join(lines)


def _outsource_lines(orders, builds, by_outcome) -> list[str]:
    from printfloor.planner import PlanSettings, is_long_exclusive
    from printfloor.loader import load_floor

    machines, _loaded = load_floor()
    lines: list[str] = []
    found = [order for order in orders if is_long_exclusive(order, machines, PlanSettings())]
    if not found:
        lines.append("No order is a single part that occupies its only machine for a day or more.")
        return lines
    for order in found:
        owned = [build for build in builds if any(oid == order.order_id for oid, _c in build.contents)]
        if not owned or owned[0].start is None or owned[0].unload is None:
            continue
        build = owned[0]
        hours = (build.unload - build.start).total_seconds() / 3600
        item = by_outcome[order.order_id]
        same_machine = [
            other
            for other in by_outcome.values()
            if other.late_hours > 1e-9
            and other.order_id != order.order_id
            and any(
                b.machine_id == build.machine_id and any(oid == other.order_id for oid, _c in b.contents)
                for b in builds
            )
        ]
        lines.append(
            f"{order.order_id} ({order.customer}) is one part and fits only {build.machine_id}. "
            f"That build occupies the machine for {hours:.1f} h and the order is packed {_iso(item.packed_at)} "
            f"({item.late_hours:.1f} h late). Sending that one part to an outside machine with a tall enough Z "
            f"frees those {hours:.1f} h. {len(same_machine)} other late orders also use {build.machine_id}; "
            "they are the ones that time could reach. It does not make a Monday-due build of 28 h finish on Monday."
        )
    return lines


def _question_lines(scenarios: list[Scenario], published: Scenario) -> list[str]:
    base = next(
        (
            item
            for item in scenarios
            if item.role == "eligible"
            and item.rush_policy == published.rush_policy
            and item.orientation_policy == published.orientation_policy
            and abs(item.packing_density - published.packing_density) < 1e-9
        ),
        None,
    )
    if base is None:
        return ["- The sweep did not keep a row matching the printed schedule."]
    ranked = []
    for item in scenarios:
        if item is base or item.role != "sensitivity" or item.operators is not None:
            continue
        ranked.append((abs(item.late_packed - base.late_packed), abs(item.packed_score - base.packed_score), item))
    ranked.sort(key=lambda row: (-row[0], -row[1]))
    lines: list[str] = []
    seen: set[str] = set()
    for _late_gap, _score_gap, item in ranked:
        label = _sens_label(item, base)
        if label in seen:
            continue
        seen.add(label)
        lines.append(
            f"- {label}: {item.late_packed} late orders, score {item.packed_score:.0f}. "
            f"The printed plan has {published.late_packed} late orders, score {published.packed_score:.0f}."
        )
        if len(lines) == 3:
            break
    for item in scenarios:
        if abs(item.late_tail_eps) > 1e-9:
            continue
        if item.rush_policy != published.rush_policy or item.orientation_policy != published.orientation_policy:
            continue
        lines.append(
            f"- Tail slope 0 on the same builds: {item.late_packed} late orders, score {item.packed_score:.0f}. "
            f"Slope 0.05 on those builds is {base.late_packed} late, score {base.packed_score:.0f}. "
            f"The printed plan, after the reorder, has {published.late_packed} late orders."
        )
        break
    for item in scenarios:
        if item.operators != 1 or item.handling_minutes != 20:
            continue
        lines.append(
            f"- One operator, 20 minutes on each start and each unload: {item.late_packed} late orders "
            f"against {base.late_packed} when those visits may overlap. "
            f"The printed plan does not queue them and has {published.late_packed} late orders."
        )
        break
    return lines


def _sens_label(item: Scenario, base: Scenario) -> str:
    if abs(item.packing_density - base.packing_density) > 1e-9:
        return f"Packing density {item.packing_density:.0%} (README allows about 35%; this row is sensitivity only)"
    if item.cooldown_basis != base.cooldown_basis:
        return f"SLS cool-down `{item.cooldown_basis}` instead of `{base.cooldown_basis}`"
    if item.use_alternatives != base.use_alternatives:
        return "Accepting the customer substitutions in overrides"
    if item.dye_pooling != base.dye_pooling:
        return f"Dye pooling {item.dye_pooling}"
    if abs(item.late_cap - base.late_cap) > 1e-9:
        return f"Late-hour cap {item.late_cap:.0f} h instead of {base.late_cap:.0f} h"
    if item.weight_profile != base.weight_profile:
        return f"Priority weights `{item.weight_profile}` instead of `{base.weight_profile}`"
    if item.operators != base.operators or item.handling_minutes != base.handling_minutes:
        head = "unlimited" if item.operators is None else str(item.operators)
        return f"Operators {head}, handling {item.handling_minutes} min on each start and unload"
    if abs(item.late_tail_eps - base.late_tail_eps) > 1e-9:
        return (
            f"Tail slope {item.late_tail_eps:g} instead of {base.late_tail_eps:g} "
            "(same builds, rescored; the late count does not move)"
        )
    return f"{item.rush_policy} / {item.orientation_policy}"


def _iso(moment: datetime | None) -> str:
    if moment is None:
        return ""
    return moment.strftime("%Y-%m-%d %H:%M")
