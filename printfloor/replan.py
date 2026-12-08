"""Freeze builds that have already started, apply one event, plan the rest.

`machine_down` while a build is on that machine scraps that build and returns
its parts to the pool. A build with start < now on a machine that is still up
is kept. The planner has no hole in the middle of a week, so a down window
that contains `now` holds the machine until the window ends.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from printfloor.loader import load_orders
from printfloor.models import Build, Machine, Order, Overrides
from printfloor.planner import PlanSettings, plan
from printfloor.postproc import pack_orders


def replan_text(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
    schedule: dict,
    now: datetime,
    events: list[str],
    operators: int | None = None,
    handling_minutes: int | None = None,
) -> str:
    settings = _settings(schedule)
    if operators is not None or handling_minutes is not None:
        settings = replace(
            settings,
            operators=settings.operators if operators is None else operators,
            handling_minutes=settings.handling_minutes if handling_minutes is None else handling_minutes,
        )
    old_builds = tuple(_build_from(row) for row in schedule["builds"])
    parsed = [_parse_event(text) for text in events]
    down = [item for item in parsed if item["kind"] == "machine_down"]
    frozen: list[Build] = []
    cancelled: list[Build] = []
    for build in old_builds:
        if build.start is None or build.start >= now:
            continue
        window = next(
            (
                item
                for item in down
                if item["machine"] == build.machine_id and item["start"] <= now < item["end"]
            ),
            None,
        )
        in_progress = build.unload is None or build.unload > now
        if window is not None and in_progress:
            cancelled.append(build)
            continue
        frozen.append(build)
    kept_qty: dict[str, int] = {}
    for build in frozen:
        for order_id, count in build.contents:
            kept_qty[order_id] = kept_qty.get(order_id, 0) + count
    working = list(orders)
    for event in parsed:
        if event["kind"] == "new_order":
            for extra in load_orders(Path(event["path"])):
                if any(order.order_id == extra.order_id for order in working):
                    raise ValueError(f"new order {extra.order_id} already exists")
                working.append(extra)
        elif event["kind"] == "due_change":
            working = [_retarget(order, event) for order in working]
    replanned: list[Order] = []
    for order in working:
        left = order.qty - kept_qty.get(order.order_id, 0)
        if left <= 0:
            continue
        replanned.append(order if left == order.qty else replace(order, qty=left))
    fresh = _hold_machines(machines, overrides, frozen, down, now)
    settings = replace(
        settings,
        down_windows=tuple((item["machine"], item["start"], item["end"]) for item in down),
    )
    pins: list[datetime] = []
    if settings.operators is not None and settings.handling_minutes > 0:
        for build in frozen:
            if build.start is not None and build.start >= now:
                pins.append(build.start)
            if build.unload is not None and build.unload >= now:
                pins.append(build.unload)
        settings = replace(settings, operator_pins=tuple(pins))
    result = plan(machines, tuple(replanned), fresh, settings)
    fresh_builds = _unique_ids(result.builds, frozen, cancelled)
    packed = pack_frozen_and_new(tuple(working), frozen, fresh_builds, settings.dye_pooling)
    return _diff(now, events, frozen, cancelled, fresh_builds, schedule, packed)


def pack_frozen_and_new(orders, frozen, fresh, dye_pooling: str = "off"):
    """Pack each order from the parts already on a machine and the parts planned now.

    Frozen contents are not planned again, so they are not in `fresh`. Passing
    both sets is what makes a split order wait for every piece. Passing either
    set twice would prep the same pieces twice.
    """

    return pack_orders(tuple(orders), tuple(frozen) + tuple(fresh), dye_pooling)


def _unique_ids(builds: tuple[Build, ...], frozen: list[Build], cancelled: list[Build]) -> tuple[Build, ...]:
    """New builds must not reuse an id that the frozen or scrapped plan already printed."""

    reserved = {build.build_id for build in frozen}
    reserved.update(build.build_id for build in cancelled)
    numbered: list[Build] = []
    n = 1
    for build in builds:
        while True:
            candidate = f"R-B{n:03d}"
            n += 1
            if candidate not in reserved:
                break
        reserved.add(candidate)
        numbered.append(replace(build, build_id=candidate))
    return tuple(numbered)


def _hold_machines(machines, overrides, frozen, down, now) -> Overrides:
    initial = dict(overrides.machine_initial)
    for machine in machines:
        current = initial.get(machine.machine_id)
        free = current.free_at if current is not None else now
        if free < now:
            free = now
        for build in frozen:
            if build.machine_id == machine.machine_id and build.unload is not None and build.unload > free:
                free = build.unload
        for window in down:
            if window["machine"] != machine.machine_id:
                continue
            if window["start"] <= now < window["end"] and window["end"] > free:
                free = window["end"]
        if current is None:
            from printfloor.models import MachineInitial

            initial[machine.machine_id] = MachineInitial(machine.machine_id, free, "")
        else:
            initial[machine.machine_id] = replace(current, free_at=free)
    return replace(overrides, machine_initial=initial)


def _retarget(order: Order, event: dict) -> Order:
    if order.order_id != event["order_id"]:
        return order
    return replace(order, due=event["due"])


def _diff(now, events, frozen, cancelled, builds, schedule, packed) -> str:
    old_late = {
        row["order_id"]: float(row["late_hours"])
        for row in schedule.get("orders", [])
        if row.get("kind") != "unscheduled"
    }
    new_by = {item.order_id: item for item in packed.outcomes}
    newly = []
    saved = []
    for order_id, old_hours in old_late.items():
        item = new_by.get(order_id)
        if item is None or item.kind == "unscheduled":
            continue
        was_late = old_hours > 1e-9
        is_late = item.late_hours > 1e-9
        if not was_late and is_late:
            newly.append(f"{order_id} now {item.late_hours:.1f} h late, packed {_stamp(item.packed_at)}")
        elif was_late and not is_late:
            saved.append(order_id)
    lines = [
        f"Replan at {_stamp(now)}.",
        "Events: " + (", ".join(events) if events else "none") + ".",
        "",
        f"Frozen (started before {_stamp(now)}, kept): {len(frozen)}",
    ]
    for build in frozen:
        lines.append(f"- {build.build_id} {build.machine_id} start {_stamp(build.start)} {_contents(build)}")
    lines.append("")
    lines.append(f"Scrapped because the machine is down while they were printing: {len(cancelled)}")
    for build in cancelled:
        lines.append(f"- {build.build_id} {build.machine_id} {_contents(build)} returned to the pool")
    lines.append("")
    lines.append(f"Builds planned from {_stamp(now)}: {len(builds)}")
    for build in builds:
        lines.append(f"- {build.build_id} {build.machine_id} start {_stamp(build.start)} {_contents(build)}")
    lines.append("")
    lines.append("Newly late: " + (", ".join(newly) if newly else "none"))
    lines.append("Saved (were late, now on time): " + (", ".join(saved) if saved else "none"))
    return "\n".join(lines) + "\n"


def _settings(schedule: dict) -> PlanSettings:
    raw = schedule["settings"]
    return PlanSettings(
        rush_policy=raw["rush_policy"],
        orientation_policy=raw["orientation_policy"],
        packing_density=float(raw["packing_density"]),
        cooldown_basis=raw["cooldown_basis"],
        use_alternatives=bool(raw["use_alternatives"]),
        dye_pooling=raw["dye_pooling"],
        operators=raw.get("operators"),
        handling_minutes=int(raw.get("handling_minutes") or 0),
    )


def _build_from(row: dict) -> Build:
    return Build(
        build_id=row["build_id"],
        machine_id=row["machine_id"],
        technology=row["technology"],
        material=row["material"],
        contents=tuple((pair[0], int(pair[1])) for pair in row["contents"]),
        reason=row.get("reason", ""),
        height_mm=row.get("height_mm"),
        changeover_start=_parse_time(row.get("changeover_start")),
        changeover_end=_parse_time(row.get("changeover_end")),
        start=_parse_time(row.get("start")),
        print_end=_parse_time(row.get("print_end")),
        unload=_parse_time(row.get("unload")),
        parts_ready=_parse_time(row.get("parts_ready")),
    )


def _parse_event(text: str) -> dict:
    kind, _, rest = text.partition(":")
    if kind == "machine_down":
        machine, _, window = rest.partition(":")
        start_text, _, end_text = window.partition("/")
        return {"kind": kind, "machine": machine, "start": _parse_time(start_text), "end": _parse_time(end_text)}
    if kind == "new_order":
        return {"kind": kind, "path": rest}
    if kind == "due_change":
        order_id, _, when = rest.partition(":")
        due = _parse_time(when)
        if due is None:
            raise ValueError(f"due_change needs a datetime: {text}")
        if len(when) <= 10:
            due = due.replace(hour=17, minute=30)
        return {"kind": kind, "order_id": order_id, "due": due}
    raise ValueError(f"unknown event {text!r}")


def _parse_time(text: str | None) -> datetime | None:
    if text is None or text == "":
        return None
    return datetime.fromisoformat(text)


def _stamp(moment: datetime | None) -> str:
    if moment is None:
        return "-"
    return moment.strftime("%Y-%m-%d %H:%M")


def _contents(build: Build) -> str:
    return ", ".join(f"{order_id}:{count}" for order_id, count in build.contents)


def load_schedule(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
