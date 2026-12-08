"""Print time, operator window, and an optimistic single-order finish.

Formulas stay in decimal hours. Minutes are rounded up only when a start,
an unload, or a block of technician work is placed on the clock (decision 7).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from printfloor.geometry import bed_build_heights, choose_platform_pose
from printfloor.config import (
    BED_PACK_FRACTION,
    BED_TECHS,
    DEPOWDER_MINUTES,
    DYE_BATCH_MAX_PARTS,
    DYE_BATCH_MINUTES,
    DYE_FINISH_NAME,
    DYE_POOLING,
    FINISH_ADDED_MINUTES_PER_PART,
    LUNCH_END,
    LUNCH_START,
    MJF_BUILD_UNITS,
    MJF_OFF_MACHINE_COOL_HOURS,
    OPERATOR_WINDOW_END,
    OPERATOR_WINDOW_START,
    PLAN_START,
    PLATFORM_TECHS,
    PRINT_RULES,
    QC_PACK_MINUTES_PER_ORDER,
    RESIN_OR_VAT_SWAP_MINUTES,
    SLS_COOLDOWN_BASIS,
    SLS_FULL_CLEAN_HOURS,
    SUPPORT_REMOVAL_MINUTES,
    TECHNICIAN_COUNT,
    TECHNICIAN_SHIFT_END,
    TECHNICIAN_SHIFT_START,
    WORKING_WEEKDAYS,
    CooldownBasis,
)
from printfloor.models import Machine, MachineInitial, Order


@dataclass(frozen=True)
class LabourEstimate:
    """Technician-minutes for one order on one technology. Not divided by headcount."""

    total_minutes: int
    last_part_chain_minutes: int
    dye_batches: int


def print_hours(technology: str, height_mm: float) -> float:
    """README print-time table. Exact hours, not rounded."""

    rule = PRINT_RULES[technology]
    return rule.base_hours + rule.hours_per_mm * height_mm


def occupancy_hours(
    technology: str,
    height_mm: float,
    basis: CooldownBasis = SLS_COOLDOWN_BASIS,
) -> float:
    """Hours the machine is busy, including in-machine SLS cool-down.

    `full`: cool-down equals the whole print, warm-up included.
    `excl_warmup`: cool-down equals the sintering term only.
    """

    printed = print_hours(technology, height_mm)
    if technology != "SLS":
        return printed
    if basis == "full":
        return 2 * printed
    if basis == "excl_warmup":
        sinter = PRINT_RULES["SLS"].hours_per_mm * height_mm
        return printed + sinter
    raise ValueError(f"unknown SLS cool-down basis {basis!r}")


def hours_to_minutes_up(hours: float) -> int:
    """Round a duration up to the next whole minute. An exact minute stays put."""

    minutes = round(hours * 60, 6)
    return math.ceil(minutes - 1e-9)


def snap_to_operator_window(moment: datetime) -> datetime:
    """Earliest instant at or after `moment` when an operator may start or unload.

    The window is 08:00–20:00 inclusive, Monday–Saturday (README line 32).
    """

    cursor = _drop_seconds(moment)
    for _ in range(21):
        if cursor.weekday() not in WORKING_WEEKDAYS:
            cursor = _at_clock(cursor + timedelta(days=1), OPERATOR_WINDOW_START.hour, 0)
            continue
        if cursor.time() < OPERATOR_WINDOW_START:
            return _at_clock(cursor, OPERATOR_WINDOW_START.hour, OPERATOR_WINDOW_START.minute)
        if cursor.time() <= OPERATOR_WINDOW_END:
            return cursor
        cursor = _at_clock(cursor + timedelta(days=1), OPERATOR_WINDOW_START.hour, 0)
    raise RuntimeError(f"no operator window at or after {moment}")


def snap_to_technician(moment: datetime) -> datetime:
    """Earliest instant at or after `moment` when a technician can be given work."""

    cursor = _drop_seconds(moment)
    for _ in range(21):
        if cursor.weekday() not in WORKING_WEEKDAYS:
            cursor = _at_clock(cursor + timedelta(days=1), TECHNICIAN_SHIFT_START.hour, 0)
            continue
        clock = cursor.time()
        if clock < TECHNICIAN_SHIFT_START:
            return _at_clock(cursor, TECHNICIAN_SHIFT_START.hour, TECHNICIAN_SHIFT_START.minute)
        if clock < LUNCH_START:
            return cursor
        if clock < LUNCH_END:
            return _at_clock(cursor, LUNCH_END.hour, LUNCH_END.minute)
        if clock < TECHNICIAN_SHIFT_END:
            return cursor
        cursor = _at_clock(cursor + timedelta(days=1), TECHNICIAN_SHIFT_START.hour, 0)
    raise RuntimeError(f"no technician shift at or after {moment}")


def add_technician_minutes(start: datetime, minutes: int) -> datetime:
    """Advance a splittable block of work. Pieces may stop for lunch and continue after.

    This is a lower bound on elapsed time, not a placed task. An atomic task uses
    `place_atomic_block`, which keeps the whole block inside one shift segment.
    """

    cursor = snap_to_technician(start)
    if minutes <= 0:
        return cursor
    left = minutes
    while left > 0:
        segment_end = _segment_end(cursor)
        available = int((segment_end - cursor).total_seconds() // 60)
        if available <= 0:
            cursor = snap_to_technician(segment_end)
            continue
        take = min(left, available)
        cursor += timedelta(minutes=take)
        left -= take
        if left > 0:
            cursor = snap_to_technician(segment_end)
    return cursor


def place_atomic_block(ready: datetime, minutes: int) -> tuple[datetime, datetime]:
    """Place one contiguous task inside a single shift segment.

    A block that would run into lunch or 17:00 starts at the next segment instead.
    """

    if minutes < 0:
        raise ValueError("minutes must be >= 0")
    cursor = snap_to_technician(ready)
    if minutes == 0:
        return cursor, cursor
    for _ in range(21):
        segment_end = _segment_end(cursor)
        available = int((segment_end - cursor).total_seconds() // 60)
        if available >= minutes:
            return cursor, cursor + timedelta(minutes=minutes)
        cursor = snap_to_technician(segment_end)
    raise RuntimeError(f"cannot place a {minutes} min block at {ready}")


@dataclass(frozen=True)
class AssignedBlock:
    technician: int
    start: datetime
    end: datetime


def assign_atomic_blocks(
    ready: datetime,
    minutes_each: tuple[int, ...] | list[int],
    technicians: int = TECHNICIAN_COUNT,
) -> tuple[AssignedBlock, ...]:
    """Give each block to the technician who is free first. At most `technicians` run at once."""

    if technicians < 1:
        raise ValueError("technicians must be >= 1")
    free_at = [ready for _ in range(technicians)]
    placed: list[AssignedBlock] = []
    for minutes in minutes_each:
        index = min(range(technicians), key=lambda item: (free_at[item], item))
        start, end = place_atomic_block(free_at[index], minutes)
        free_at[index] = end
        placed.append(AssignedBlock(index, start, end))
    return tuple(placed)


def technician_minutes_available(until: datetime, start: datetime = PLAN_START) -> int:
    """Working minutes of one technician from `start` up to `until`.

    Lunch and time after 17:00 do not count. A due time of 17:30 stops at 17:00.
    """

    if until <= start:
        return 0
    total = 0
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)
    while day.date() <= until.date():
        if day.weekday() in WORKING_WEEKDAYS:
            for seg_start, seg_end in (
                (TECHNICIAN_SHIFT_START, LUNCH_START),
                (LUNCH_END, TECHNICIAN_SHIFT_END),
            ):
                window_start = day.replace(hour=seg_start.hour, minute=seg_start.minute)
                window_end = day.replace(hour=seg_end.hour, minute=seg_end.minute)
                lower = max(window_start, start)
                upper = min(window_end, until)
                if upper > lower:
                    total += int((upper - lower).total_seconds() // 60)
        day += timedelta(days=1)
    return total


def build_occupancy_hours(
    order: Order,
    machine: Machine,
    policy: str = "best_throughput",
    fraction: float = BED_PACK_FRACTION,
) -> tuple[float, ...] | None:
    """Occupancy of each build if this order runs alone on `machine`.

    The longest entry is the indivisible block: one build cannot be split
    across machines. SLA/DLP use `policy`. Powder height uses `fraction`.
    """

    if machine.technology in PLATFORM_TECHS:
        choice = choose_platform_pose(
            order.bbox_x_mm,
            order.bbox_y_mm,
            order.bbox_z_mm,
            order.qty,
            machine,
            policy,
        )
        if choice is None or choice.builds < 1:
            return None
        one = choice.machine_hours / choice.builds
        return tuple(one for _ in range(choice.builds))
    if machine.technology in BED_TECHS:
        heights = bed_build_heights(
            order.bbox_x_mm,
            order.bbox_y_mm,
            order.bbox_z_mm,
            order.qty,
            machine,
            fraction,
        )
        if not heights:
            return None
        return tuple(occupancy_hours(machine.technology, height) for height in heights)
    return None


def minimum_occupancy_hours(
    order: Order,
    machine: Machine,
    policy: str = "best_throughput",
    fraction: float = BED_PACK_FRACTION,
) -> float | None:
    """Machine-hours for this order alone on `machine`, with no queue and no changeover.

    SLA/DLP use `policy`. A one-part powder build stays at its geometric height.
    """

    hours = build_occupancy_hours(order, machine, policy, fraction)
    if hours is None:
        return None
    return sum(hours)


def estimate_labour(order: Order, technology: str, dye_pooling: str = DYE_POOLING) -> LabourEstimate:
    """Real blocks for one order (decision 5). Pooling off uses this order's qty only.

    Dye pooling across orders is a sweep option. This estimate never sees
    another order, so `on` and `off` match until the scheduler merges batches.
    """

    if technology in PLATFORM_TECHS:
        base = SUPPORT_REMOVAL_MINUTES
    elif technology in BED_TECHS:
        base = DEPOWDER_MINUTES
    else:
        raise ValueError(f"no post-processing step for technology {technology!r}")
    if order.finish == DYE_FINISH_NAME:
        added = 0
        batches = math.ceil(order.qty / DYE_BATCH_MAX_PARTS)
        dye_minutes = batches * DYE_BATCH_MINUTES
        chain = base + DYE_BATCH_MINUTES + QC_PACK_MINUTES_PER_ORDER
    else:
        if order.finish not in FINISH_ADDED_MINUTES_PER_PART:
            raise ValueError(f"unknown finish {order.finish!r}")
        added = FINISH_ADDED_MINUTES_PER_PART[order.finish]
        batches = 0
        dye_minutes = 0
        chain = base + added + QC_PACK_MINUTES_PER_ORDER
    if dye_pooling not in {"off", "on"}:
        raise ValueError(f"unknown dye_pooling {dye_pooling!r}")
    total = (base + added) * order.qty + dye_minutes + QC_PACK_MINUTES_PER_ORDER
    return LabourEstimate(total, chain, batches)


def changeover_minutes(machine: Machine, material: str, loaded: str | None = None) -> int:
    """Minutes to switch `machine` onto `material`. Zero when it is already loaded.

    SLA/DLP: resin or vat swap. SLS that lists more than one material: full clean.
    A machine that lists one material cannot switch. `loaded` overrides the
    material recorded on the machine when a later build has changed it.
    """

    current = machine.material_loaded if loaded is None else loaded
    if current == material:
        return 0
    if machine.technology in PLATFORM_TECHS:
        return RESIN_OR_VAT_SWAP_MINUTES
    if machine.technology == "SLS" and len(machine.materials_supported) > 1:
        return hours_to_minutes_up(SLS_FULL_CLEAN_HOURS)
    return 0


def changeover_runs_unattended(machine: Machine, material: str, loaded: str | None = None) -> bool:
    """The 8 h SLS clean keeps going after the operator has started it."""

    return (
        changeover_minutes(machine, material, loaded) > 0
        and machine.technology == "SLS"
        and len(machine.materials_supported) > 1
    )


def place_operator_changeover(ready: datetime, minutes: int) -> tuple[datetime, datetime]:
    """Place a changeover that an operator must attend for the whole block."""

    start = _fit_attended_block(ready, minutes)
    return start, start + timedelta(minutes=minutes)


@dataclass(frozen=True)
class AloneFinish:
    """Optimistic packed time for one order alone on one machine."""

    machine_id: str
    technology: str
    packed_at: datetime
    height_mm: float
    print_hours: float
    occupancy_hours: float
    builds: int
    build_starts: tuple[datetime, ...]


def packed_by_free_bench(
    first_ready: datetime,
    last_ready: datetime,
    order: Order,
    technology: str,
) -> datetime:
    """When a free bench would pack the order. Does not book a technician.

    Same estimate as `earliest_alone_finish`: the last part's chain from the
    last ready time, and the whole order's labour divided across the bench
    from the first ready time. Shift and lunch are in `add_technician_minutes`.
    The live queue is not. An estimate must not take a slot the real pack will need.
    """

    labour = estimate_labour(order, technology)
    parallel_minutes = math.ceil(labour.total_minutes / TECHNICIAN_COUNT)
    return max(
        add_technician_minutes(last_ready, labour.last_part_chain_minutes),
        add_technician_minutes(first_ready, parallel_minutes),
    )


def earliest_alone_finish(
    order: Order,
    machine: Machine,
    initial: MachineInitial,
    *,
    build_heights_mm: tuple[float, ...],
    basis: CooldownBasis = SLS_COOLDOWN_BASIS,
) -> AloneFinish:
    """No queue. Each build uses its own height. Labour uses the real last-part chain."""

    if not build_heights_mm:
        raise ValueError("build_heights_mm must not be empty")
    tallest = max(build_heights_mm)
    printed = print_hours(machine.technology, tallest)
    occupied = occupancy_hours(machine.technology, tallest, basis)
    ready_times: list[datetime] = []
    cursor = initial.free_at
    swap = changeover_minutes(machine, order.material)
    if swap:
        if changeover_runs_unattended(machine, order.material):
            clean_start = snap_to_operator_window(cursor)
            cursor = clean_start + timedelta(minutes=swap)
        else:
            clean_start = _fit_attended_block(cursor, swap)
            cursor = clean_start + timedelta(minutes=swap)
    units = _unit_count(machine, initial)
    cool = _cool_after_unload(machine, initial)
    unit_ready = [cursor for _ in range(units)]
    engine_ready = cursor
    build_starts: list[datetime] = []
    for height_mm in build_heights_mm:
        occupy_minutes = hours_to_minutes_up(occupancy_hours(machine.technology, height_mm, basis))
        unit_index = min(range(units), key=lambda index: unit_ready[index])
        start = snap_to_operator_window(max(engine_ready, unit_ready[unit_index]))
        build_starts.append(start)
        print_end = start + timedelta(minutes=occupy_minutes)
        unload = snap_to_operator_window(print_end)
        engine_ready = unload
        unit_ready[unit_index] = unload + timedelta(minutes=hours_to_minutes_up(cool))
        ready_times.append(unit_ready[unit_index])
    first_ready = min(ready_times)
    last_ready = max(ready_times)
    packed_at = packed_by_free_bench(first_ready, last_ready, order, machine.technology)
    return AloneFinish(
        machine_id=machine.machine_id,
        technology=machine.technology,
        packed_at=packed_at,
        height_mm=tallest,
        print_hours=printed,
        occupancy_hours=occupied,
        builds=len(build_heights_mm),
        build_starts=tuple(build_starts),
    )


def _fit_attended_block(ready: datetime, minutes: int) -> datetime:
    """Earliest start at or after `ready` whose whole block sits in one operator window."""

    start = snap_to_operator_window(ready)
    for _ in range(21):
        end = start + timedelta(minutes=minutes)
        if end.date() == start.date() and end.time() <= OPERATOR_WINDOW_END:
            return start
        start = snap_to_operator_window(_at_clock(start + timedelta(days=1), 0, 0))
    raise RuntimeError(f"cannot place a {minutes} min operator block at {ready}")


def _unit_count(machine: Machine, initial: MachineInitial) -> int:
    if initial.build_units is not None:
        return initial.build_units
    if machine.technology == "MJF":
        return MJF_BUILD_UNITS
    return 1


def _cool_after_unload(machine: Machine, initial: MachineInitial) -> float:
    if initial.off_machine_cool_hours is not None:
        return initial.off_machine_cool_hours
    if machine.technology == "MJF":
        return MJF_OFF_MACHINE_COOL_HOURS
    return 0.0


def _segment_end(moment: datetime) -> datetime:
    if moment.time() < LUNCH_START:
        return _at_clock(moment, LUNCH_START.hour, LUNCH_START.minute)
    return _at_clock(moment, TECHNICIAN_SHIFT_END.hour, TECHNICIAN_SHIFT_END.minute)


def _drop_seconds(moment: datetime) -> datetime:
    if moment.second or moment.microsecond:
        return moment.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return moment


def _at_clock(moment: datetime, hour: int, minute: int) -> datetime:
    return moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
