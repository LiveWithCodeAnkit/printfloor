"""CLI. M0 loads the floor. M1 prints the findings table."""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import argparse

from printfloor.config import (
    BED_PACK_FRACTION,
    HORIZON_END,
    ORIENTATION_POLICY,
    ORIENTATION_POLICIES,
    PLAN_START,
    RUSH_POLICIES,
    RUSH_POLICY,
)
from printfloor.loader import load_floor, load_overrides
from printfloor.models import Machine, MachineInitial, Order, Overrides
from printfloor.planner import PlanSettings
from printfloor.validate import format_capacity_table, render_findings, validate


def render_show(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
) -> str:
    """Text dump of the parsed floor. Notes are printed, not interpreted."""

    lines: list[str] = [
        "Print-floor data (parsed, not scheduled)",
        f"Plan start:  {PLAN_START:%Y-%m-%d %H:%M}",
        f"Horizon end: {HORIZON_END:%Y-%m-%d %H:%M}",
        f"use_alternatives: {overrides.use_alternatives} (recorded, not applied)",
        "",
        f"Machines ({len(machines)})",
    ]
    for machine in machines:
        initial = overrides.machine_initial.get(machine.machine_id)
        lines.extend(_format_machine(machine, initial))
    lines.append("")
    lines.append(f"Orders ({len(orders)})")
    for order in orders:
        lines.append(_format_order(order))
    noted = sum(1 for order in orders if order.notes)
    lines.extend(
        [
            "",
            (
                f"Parsed {len(machines)} machines and {len(orders)} orders. "
                f"{noted} orders have notes. Status text was not parsed."
            ),
        ]
    )
    return "\n".join(lines)


def _format_machine(machine: Machine, initial: MachineInitial | None) -> list[str]:
    envelope = (
        f"{_num(machine.build_x_mm)} x {_num(machine.build_y_mm)} x {_num(machine.build_z_mm)} mm"
    )
    supported = "; ".join(machine.materials_supported)
    if initial is None:
        free = "MISSING from overrides.json"
        reason = ""
    else:
        free = f"{initial.free_at:%Y-%m-%d %H:%M}"
        reason = initial.blocked_reason
    block = [
        f"{machine.machine_id}  {machine.technology}  envelope {envelope}",
        f"  loaded: {machine.material_loaded}",
        f"  supported: {supported}",
        f"  status: {machine.status_at_0800_mon}",
        f"  free_at (transcribed, not parsed): {free}",
    ]
    if reason:
        block.append(f"  blocked_reason: {reason}")
    if machine.notes:
        block.append(f"  notes: {machine.notes}")
    return block


def _format_order(order: Order) -> str:
    bbox = f"{_num(order.bbox_x_mm)}x{_num(order.bbox_y_mm)}x{_num(order.bbox_z_mm)}"
    tech = "|".join(order.allowed_technology)
    note = order.notes if order.notes else "-"
    return (
        f"{order.order_id} | {order.customer} | {order.part_name} | qty={order.qty} | "
        f"{order.material} | {order.finish} | {tech} | {bbox} mm | "
        f"{_num(order.part_volume_cm3)} cm3 | due {order.due:%Y-%m-%d %H:%M} | "
        f"{order.priority} | {note}"
    )


def _num(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return str(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print-floor weekly planner")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("show", help="Print machines and orders loaded from data/")
    sub.add_parser("validate", help="Print data-quality and feasibility findings")

    plan_cmd = sub.add_parser("plan", help="Dispatch print builds, pack them, and score the sweep")
    plan_cmd.add_argument("--scenario", default=None)
    plan_cmd.add_argument("--rush-policy", default=None, choices=RUSH_POLICIES)
    plan_cmd.add_argument("--packing-density", type=float, default=None)
    plan_cmd.add_argument("--orientation-policy", default=None, choices=ORIENTATION_POLICIES)
    plan_cmd.add_argument("--operators", type=int, default=None)
    plan_cmd.add_argument("--handling-minutes", type=int, default=None)

    replan = sub.add_parser("replan", help="Freeze builds that already started and plan the rest")
    replan.add_argument("--now", required=True)
    replan.add_argument("--event", action="append", default=[])
    replan.add_argument("--schedule", default="out/schedule.json")
    replan.add_argument("--operators", type=int, default=None)
    replan.add_argument("--handling-minutes", type=int, default=None)

    what_if = sub.add_parser("what_if", help="Plan again with one order left off the floor")
    what_if.add_argument("action", choices=["remove"])
    what_if.add_argument("order_id")
    what_if.add_argument("--schedule", default="out/schedule.json")

    args = parser.parse_args(argv)
    if args.command == "show":
        machines, orders = load_floor()
        overrides = load_overrides()
        print(render_show(machines, orders, overrides))
        return 0
    if args.command == "validate":
        machines, orders = load_floor()
        overrides = load_overrides()
        findings = validate(machines, orders, overrides)
        print(render_findings(findings))
        table = format_capacity_table(findings)
        if table:
            print()
            print(table)
        print(f"{len(orders)} orders kept.")
        return 0
    if args.command == "plan":
        forced = None
        wants_operators = args.operators is not None or args.handling_minutes is not None
        if args.operators is not None and args.operators < 1:
            print("operators must be at least 1.", file=sys.stderr)
            return 2
        if args.handling_minutes is not None and args.handling_minutes < 0:
            print("handling minutes must be >= 0.", file=sys.stderr)
            return 2
        if (
            args.rush_policy is not None
            or args.packing_density is not None
            or args.orientation_policy is not None
            or wants_operators
        ):
            if args.packing_density is not None and not 0 < args.packing_density <= 1:
                print("packing density must be between 0 and 1.", file=sys.stderr)
                return 2
            forced = PlanSettings(
                rush_policy=args.rush_policy or RUSH_POLICY,
                packing_density=args.packing_density if args.packing_density is not None else BED_PACK_FRACTION,
                orientation_policy=args.orientation_policy or ORIENTATION_POLICY,
                operators=args.operators,
                handling_minutes=0 if args.handling_minutes is None else args.handling_minutes,
            )
        machines, orders = load_floor()
        overrides = load_overrides()
        from printfloor.scoring import present

        print(present(machines, orders, overrides, forced, Path("out") / "scenarios.csv"))
        return 0
    if args.command == "replan":
        from datetime import datetime

        from printfloor.replan import load_schedule, replan_text

        schedule_path = Path(args.schedule)
        if not schedule_path.exists():
            print("No schedule yet. Run plan first.", file=sys.stderr)
            return 2
        now = datetime.fromisoformat(args.now)
        machines, orders = load_floor()
        overrides = load_overrides()
        text = replan_text(
            machines,
            orders,
            overrides,
            load_schedule(schedule_path),
            now,
            args.event,
            operators=args.operators,
            handling_minutes=args.handling_minutes,
        )
        diff_path = Path("out") / "replan_diff.md"
        diff_path.parent.mkdir(parents=True, exist_ok=True)
        diff_path.write_text(text, encoding="utf-8")
        print(text)
        return 0
    if args.command == "what_if":
        from printfloor.replan import _settings, load_schedule
        from printfloor.what_if import plan_without

        schedule_path = Path(args.schedule)
        if not schedule_path.exists():
            print("No schedule yet. Run plan first.", file=sys.stderr)
            return 2
        schedule = load_schedule(schedule_path)
        machines, orders = load_floor()
        overrides = load_overrides()
        if not any(order.order_id == args.order_id for order in orders):
            print(f"No order {args.order_id}.", file=sys.stderr)
            return 2
        settings = _settings(schedule)
        revised = plan_without(machines, orders, overrides, settings, args.order_id)
        baseline_late = [
            row["order_id"]
            for row in schedule.get("orders", [])
            if row.get("kind") != "unscheduled" and float(row.get("late_hours", 0)) > 1e-9
        ]
        was = args.order_id in baseline_late
        saved = sorted(set(baseline_late) - {args.order_id} - set(revised.late_ids))
        newly = sorted(set(revised.late_ids) - set(baseline_late))
        place = "was late" if was else "was on time"
        saved_text = ", ".join(saved) if saved else "none"
        newly_text = ", ".join(newly) if newly else "none"
        print(
            f"Remove {args.order_id} ({place} on the printed plan, {len(baseline_late)} late). "
            f"Same dispatch, reorder, and local search: {revised.late_packed} late, score {revised.packed_score:.2f}. "
            f"Previously late orders that finish on time: {saved_text}. "
            f"Orders that become late: {newly_text}."
        )
        return 0
    print(f"{args.command} is not implemented yet.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
