"""Order-driven dispatch.

Take the most urgent open order, put its next build on the feasible machine
that finishes the remaining quantity soonest, then fill that build only when
the extra parts finish their order or remove one of its later builds.
`yield_long` lets a one-part order that occupies its only machine for a day or
more wait. Lateness of a build is parts-ready versus due. MJF parts are ready
after the off-machine cool.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from printfloor.config import (
    BED_PACK_FRACTION,
    BED_TECHS,
    DYE_POOLING,
    HANDLING_MINUTES,
    HORIZON_END,
    OPERATOR_CONCURRENCY,
    LONG_BUILD_HOURS,
    MJF_BUILD_UNITS,
    MJF_OFF_MACHINE_COOL_HOURS,
    ORIENTATION_POLICY,
    ORIENTATION_POLICIES,
    PLAN_START,
    PLATFORM_TECHS,
    PRIORITY_BONUS_HOURS,
    RUSH_POLICY,
    RUSH_POLICIES,
    SLS_COOLDOWN_BASIS,
    CooldownBasis,
)
from printfloor.geometry import (
    bed_chunk_size,
    choose_platform_pose,
    fitting_orientations,
    lowest_orientation,
    platform_capacity,
    shelf_pack,
)
from printfloor.models import Build, Machine, Order, Overrides
from printfloor.operators import OperatorBoard
from printfloor.scoring import total_score
from printfloor.timing import (
    changeover_minutes,
    changeover_runs_unattended,
    estimate_labour,
    hours_to_minutes_up,
    minimum_occupancy_hours,
    occupancy_hours,
    packed_by_free_bench,
    place_operator_changeover,
    print_hours,
    snap_to_operator_window,
)


@dataclass(frozen=True)
class PlanSettings:
    """Knobs the sweep will vary. Defaults match the locked decisions."""

    rush_policy: str = RUSH_POLICY
    packing_density: float = BED_PACK_FRACTION
    orientation_policy: str = ORIENTATION_POLICY
    cooldown_basis: CooldownBasis = SLS_COOLDOWN_BASIS
    use_alternatives: bool = False
    dye_pooling: str = DYE_POOLING
    # Filled by the reorder pass from the previous run. Empty during the sweep.
    lead_order_ids: frozenset[str] = frozenset()
    # None operators, or zero handling minutes, does not queue starts.
    operators: int | None = OPERATOR_CONCURRENCY
    handling_minutes: int = HANDLING_MINUTES
    # Visits already promised (a frozen build). Replan fills this. A fresh plan does not.
    operator_pins: tuple[datetime, ...] = ()
    # When set, lead orders stay in the pool even if defer would have left them out.
    force_lead: bool = False
    # (machine_id, start, end) intervals where that machine cannot be occupied.
    # Empty on a normal plan. Replan fills this from machine_down events.
    down_windows: tuple[tuple[str, datetime, datetime], ...] = ()

    def __post_init__(self) -> None:
        if self.rush_policy not in RUSH_POLICIES:
            raise ValueError(f"unknown rush_policy {self.rush_policy!r}")
        if not 0 < self.packing_density <= 1:
            raise ValueError("packing_density must be in (0, 1]")
        if self.orientation_policy not in ORIENTATION_POLICIES:
            raise ValueError(f"unknown orientation_policy {self.orientation_policy!r}")
        if self.cooldown_basis not in ("full", "excl_warmup"):
            raise ValueError(f"unknown cooldown basis {self.cooldown_basis!r}")
        if self.dye_pooling not in ("off", "on"):
            raise ValueError(f"unknown dye_pooling {self.dye_pooling!r}")
        if self.operators is not None and self.operators < 1:
            raise ValueError("operators must be at least 1")
        if self.handling_minutes < 0:
            raise ValueError("handling_minutes must be >= 0")


@dataclass(frozen=True)
class PlanResult:
    builds: tuple[Build, ...]
    unscheduled: tuple[tuple[str, str], ...]
    report: str


@dataclass
class _Cursor:
    machine: Machine
    loaded: str
    engine_free: datetime
    unit_free: list[datetime]
    cool_hours: float

    def clone(self) -> _Cursor:
        return _Cursor(self.machine, self.loaded, self.engine_free, list(self.unit_free), self.cool_hours)


@dataclass(frozen=True)
class _Timed:
    changeover_start: datetime | None
    changeover_end: datetime | None
    start: datetime
    print_end: datetime
    unload: datetime
    parts_ready: datetime
    cursor: _Cursor


def plan(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
    settings: PlanSettings | None = None,
) -> PlanResult:
    """Schedule every feasible order. Infeasible orders are listed, not dropped."""

    settings = settings or PlanSettings()
    if settings.use_alternatives:
        orders = _substitute(orders, overrides)
    cursors = _init_cursors(machines, overrides)
    by_id = {order.order_id: order for order in orders}
    remaining: dict[str, int] = {}
    unscheduled: list[tuple[str, str]] = []
    for order in orders:
        if _feasible(order, machines):
            remaining[order.order_id] = order.qty
        else:
            unscheduled.append(
                (
                    order.order_id,
                    f"No allowed machine both supports {order.material} and can hold one part. The order is kept.",
                )
            )
    builds: list[Build] = []
    board = OperatorBoard(settings.operators, settings.handling_minutes)
    for moment in settings.operator_pins:
        board.pin(moment)
    guard = 0
    while any(qty > 0 for qty in remaining.values()):
        guard += 1
        if guard > 10000:
            raise RuntimeError("dispatch did not finish")
        open_ids = [order_id for order_id, qty in remaining.items() if qty > 0]
        open_orders = [by_id[order_id] for order_id in open_ids]
        savable = [
            order
            for order in open_orders
            if _savable(order, remaining[order.order_id], cursors, open_orders, remaining, machines, settings)
        ]
        if settings.rush_policy == "defer" and savable:
            pool = savable
            pool_name = "savable"
        elif settings.rush_policy == "defer":
            pool = open_orders
            pool_name = "already-late"
        else:
            pool = open_orders
            pool_name = "open"
        filtered = _without_long_exclusive(pool, open_orders, machines, settings)
        if len(filtered) != len(pool):
            pool = filtered
            pool_name = "ahead of a long one-part order"
        if settings.force_lead and settings.lead_order_ids:
            already = {order.order_id for order in pool}
            for order in open_orders:
                if order.order_id in settings.lead_order_ids and order.order_id not in already:
                    pool.append(order)
                    already.add(order.order_id)
        seed = min(
            pool,
            key=lambda order: (
                0 if order.order_id in settings.lead_order_ids else 1,
                _slack(order, remaining[order.order_id], machines, settings),
                order.order_id,
            ),
        )
        placed = _place_seed(
            seed,
            remaining,
            pool,
            pool_name,
            cursors,
            machines,
            open_orders,
            settings,
            len(builds) + 1,
            board,
        )
        if placed is None:
            unscheduled.append((seed.order_id, "No feasible machine could take the next build. The order is kept."))
            del remaining[seed.order_id]
            continue
        build, cursor, used = placed
        builds.append(build)
        cursors = _replace_cursor(cursors, cursor)
        for order_id, count in used.items():
            remaining[order_id] -= count
            if remaining[order_id] < 0:
                raise RuntimeError(f"placed more of {order_id} than was open")
            if remaining[order_id] == 0:
                del remaining[order_id]
    report = _render(settings, machines, orders, overrides, tuple(builds), tuple(unscheduled))
    return PlanResult(tuple(builds), tuple(unscheduled), report)


def _place_seed(
    seed: Order,
    remaining: dict[str, int],
    pool: list[Order],
    pool_name: str,
    cursors: list[_Cursor],
    machines: tuple[Machine, ...],
    open_orders: list[Order],
    settings: PlanSettings,
    number: int,
    board: OperatorBoard,
) -> tuple[Build, _Cursor, dict[str, int]] | None:
    feasible = _feasible(seed, machines)
    blocked: list[str] = []
    candidates: list[tuple[datetime, Machine]] = []
    for machine in feasible:
        cursor = _cursor_for(cursors, machine.machine_id)
        owner = _blocked_owner(seed, remaining[seed.order_id], cursor, open_orders, remaining, machines, settings)
        if owner is not None:
            blocked.append(f"{machine.machine_id} would push {owner} past its due")
            continue
        ready = _dedicated_ready(
            cursor, seed, remaining[seed.order_id], settings, board if board.active else None
        )
        if ready is None:
            continue
        candidates.append((ready, machine))
    if not candidates:
        for machine in feasible:
            ready = _dedicated_ready(
                _cursor_for(cursors, machine.machine_id),
                seed,
                remaining[seed.order_id],
                settings,
                board if board.active else None,
            )
            if ready is not None:
                candidates.append((ready, machine))
        if blocked and candidates:
            blocked.append("that hold was released because this order had nowhere else to go")
    if not candidates:
        return None
    before = list(candidates)
    candidates = _prefer_shared_machines(candidates, seed, open_orders, machines, settings)
    if len(candidates) < len(before):
        blocked.append("left the only machine of a long one-part order free for that order")
    _finish, machine = min(candidates, key=lambda item: (item[0], item[1].machine_id))
    cursor = _cursor_for(cursors, machine.machine_id)
    others = _fill_queue(seed, pool, remaining, machines, machine, settings)
    packed = _pack(seed, remaining[seed.order_id], others, cursor, settings)
    if packed is None:
        return None
    pieces, height, fill_ratio = packed
    timed = _apply(cursor, seed.material, height, settings, board)
    used = {order.order_id: count for order, count in pieces}
    if used.get(seed.order_id, 0) < 1:
        return None
    reason = _reason(
        seed,
        pool_name,
        machine,
        feasible,
        candidates,
        blocked,
        pieces,
        height,
        timed,
        settings,
        machines,
    )
    build = Build(
        build_id=f"B{number:03d}",
        machine_id=machine.machine_id,
        technology=machine.technology,
        material=seed.material,
        contents=tuple((order.order_id, count) for order, count in pieces),
        reason=reason,
        height_mm=height,
        fill_ratio=fill_ratio,
        changeover_start=timed.changeover_start,
        changeover_end=timed.changeover_end,
        start=timed.start,
        print_end=timed.print_end,
        unload=timed.unload,
        parts_ready=timed.parts_ready,
    )
    return build, timed.cursor, used


def _fill_queue(
    seed: Order,
    pool: list[Order],
    remaining: dict[str, int],
    machines: tuple[Machine, ...],
    machine: Machine,
    settings: PlanSettings,
) -> list[tuple[Order, int]]:
    others: list[tuple[Order, int]] = []
    for order in pool:
        if order.order_id == seed.order_id:
            continue
        if order.material != seed.material:
            continue
        if machine.technology not in order.allowed_technology:
            continue
        if order.material not in machine.materials_supported:
            continue
        if not fitting_orientations(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine):
            continue
        qty = remaining.get(order.order_id, 0)
        if qty > 0:
            others.append((order, qty))
    others.sort(key=lambda item: (_slack(item[0], item[1], machines, settings), item[0].order_id))
    return others


def _pack(
    seed: Order,
    qty: int,
    others: list[tuple[Order, int]],
    cursor: _Cursor,
    settings: PlanSettings,
) -> tuple[list[tuple[Order, int]], float, float] | None:
    machine = cursor.machine
    if machine.technology in PLATFORM_TECHS:
        return _pack_platform(seed, qty, others, cursor, settings)
    if machine.technology in BED_TECHS:
        return _pack_bed(seed, qty, others, cursor, settings)
    return None


def _pack_platform(
    seed: Order,
    qty: int,
    others: list[tuple[Order, int]],
    cursor: _Cursor,
    settings: PlanSettings,
) -> tuple[list[tuple[Order, int]], float, float] | None:
    machine = cursor.machine
    seed_fp = _policy_footprint(seed, qty, machine, settings.orientation_policy)
    if seed_fp is None:
        return None
    width, depth, height, capacity = seed_fp
    count = min(qty, capacity)
    pieces: list[tuple[Order, int]] = [(seed, count)]
    for other, other_qty in others:
        other_fp = _policy_footprint(other, other_qty, machine, settings.orientation_policy)
        if other_fp is None:
            continue
        saved_pieces = pieces
        saved_height = height
        added = 0
        while added < other_qty:
            trial = _with_extra(pieces, other, added + 1)
            footprints = _footprints(trial, machine, settings.orientation_policy)
            if footprints is None or shelf_pack(footprints, machine.build_x_mm, machine.build_y_mm) is None:
                break
            new_height = max(height, other_fp[2])
            if new_height > height + 1e-9:
                old_unload = _apply(cursor, seed.material, height, settings).unload
                new_unload = _apply(cursor, seed.material, new_height, settings).unload
                if new_unload > old_unload and new_unload > seed.due:
                    break
            added += 1
            height = new_height
            pieces = trial
        if _kept_fill(other_qty, added, other_fp[3]) <= 0:
            pieces = saved_pieces
            height = saved_height
    area = 0.0
    footprints = _footprints(pieces, machine, settings.orientation_policy)
    if footprints:
        area = sum(item[0] * item[1] for item in footprints)
    bed = machine.build_x_mm * machine.build_y_mm
    return pieces, height, (area / bed if bed else 0.0)


def _pack_bed(
    seed: Order,
    qty: int,
    others: list[tuple[Order, int]],
    cursor: _Cursor,
    settings: PlanSettings,
) -> tuple[list[tuple[Order, int]], float, float] | None:
    machine = cursor.machine
    chunk = bed_chunk_size(
        seed.bbox_x_mm,
        seed.bbox_y_mm,
        seed.bbox_z_mm,
        qty,
        machine,
        settings.packing_density,
    )
    if chunk is None:
        return None
    count, height = chunk
    pieces: list[tuple[Order, int]] = [(seed, count)]
    used = count * _bbox_mm3(seed)
    xy = machine.build_x_mm * machine.build_y_mm
    budget = height * settings.packing_density * xy
    for other, other_qty in others:
        orient = lowest_orientation(other.bbox_x_mm, other.bbox_y_mm, other.bbox_z_mm, machine)
        if orient is None or orient.height_mm > height + 1e-6:
            continue
        other_volume = _bbox_mm3(other)
        room = int((budget + 1e-6 - used) // other_volume) if other_volume > 0 else 0
        added = min(other_qty, max(0, room))
        own = bed_chunk_size(
            other.bbox_x_mm,
            other.bbox_y_mm,
            other.bbox_z_mm,
            other_qty,
            machine,
            settings.packing_density,
        )
        per_build = own[0] if own is not None else other_qty
        keep = _kept_fill(other_qty, added, per_build)
        if keep:
            pieces.append((other, keep))
            used += keep * other_volume
    # Bounding-box volume over this build's own volume (height × bed). That is
    # the README 35% quantity. Dividing by the full machine envelope made a
    # short build look like 0.5%. A one-part build may exceed 35%.
    build_volume = height * xy
    return pieces, height, (used / build_volume if build_volume else 0.0)


def _policy_footprint(
    order: Order,
    qty: int,
    machine: Machine,
    policy: str,
) -> tuple[float, float, float, int] | None:
    pose = choose_platform_pose(
        order.bbox_x_mm,
        order.bbox_y_mm,
        order.bbox_z_mm,
        qty,
        machine,
        policy,
    )
    if pose is None:
        return None
    best: tuple[int, float, float, float] | None = None
    for orient in fitting_orientations(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine):
        if abs(orient.height_mm - pose.height_mm) > 1e-6:
            continue
        cap = platform_capacity(
            orient.footprint_x_mm,
            orient.footprint_y_mm,
            machine.build_x_mm,
            machine.build_y_mm,
        )
        if cap < 1:
            continue
        area = orient.footprint_x_mm * orient.footprint_y_mm
        if best is None or cap > best[0] or (cap == best[0] and area < best[1]):
            best = (cap, area, orient.footprint_x_mm, orient.footprint_y_mm)
    if best is None:
        return None
    return best[2], best[3], pose.height_mm, best[0]


def _footprints(
    pieces: list[tuple[Order, int]],
    machine: Machine,
    policy: str,
) -> list[tuple[float, float]] | None:
    found: list[tuple[float, float]] = []
    for order, count in pieces:
        fp = _policy_footprint(order, max(count, 1), machine, policy)
        if fp is None:
            return None
        found.extend((fp[0], fp[1]) for _ in range(count))
    return found


def _with_extra(pieces: list[tuple[Order, int]], order: Order, count: int) -> list[tuple[Order, int]]:
    updated: list[tuple[Order, int]] = []
    seen = False
    for current, qty in pieces:
        if current.order_id == order.order_id:
            updated.append((current, count))
            seen = True
        else:
            updated.append((current, qty))
    if not seen:
        updated.append((order, count))
    return updated


def _start_clear_of_downtime(machine: Machine, start: datetime, height: float, settings: PlanSettings) -> datetime:
    """Move `start` so the print interval misses every down window on this machine.

    A window that ends at `start` is already clear. The machine may start then.
    """

    windows = [item for item in settings.down_windows if item[0] == machine.machine_id]
    if not windows:
        return start
    for _ in range(len(windows) + 2):
        occupied_end = start + timedelta(
            minutes=hours_to_minutes_up(occupancy_hours(machine.technology, height, settings.cooldown_basis))
        )
        unload = snap_to_operator_window(occupied_end)
        blocking = [end for _mid, begin, end in windows if start < end and unload > begin]
        if not blocking:
            return start
        start = snap_to_operator_window(max(blocking))
    return start


def _occupy_outside_downtime(
    machine: Machine,
    start: datetime,
    height: float,
    settings: PlanSettings,
    board: OperatorBoard | None,
) -> datetime:
    """Pick a start outside downtime, then book the operator once at that start."""

    for _ in range(len(settings.down_windows) + 3):
        start = _start_clear_of_downtime(machine, start, height, settings)
        if board is None or not board.active:
            return start
        peeked = board.clone().reserve(start)
        if peeked == start:
            return board.reserve(start)
        start = peeked
    return board.reserve(start) if board is not None else start


def _apply(
    cursor: _Cursor,
    material: str,
    height: float,
    settings: PlanSettings,
    board: OperatorBoard | None = None,
) -> _Timed:
    machine = cursor.machine
    technology = machine.technology
    swap = changeover_minutes(machine, material, cursor.loaded)
    changeover_start: datetime | None = None
    changeover_end: datetime | None = None
    earliest = cursor.engine_free
    if swap and changeover_runs_unattended(machine, material, cursor.loaded):
        changeover_start = snap_to_operator_window(cursor.engine_free)
        changeover_end = changeover_start + timedelta(minutes=swap)
        earliest = changeover_end
    elif swap:
        changeover_start, changeover_end = place_operator_changeover(cursor.engine_free, swap)
        earliest = changeover_end
    unit_index = min(range(len(cursor.unit_free)), key=lambda index: (cursor.unit_free[index], index))
    start = snap_to_operator_window(max(earliest, cursor.engine_free, cursor.unit_free[unit_index]))
    if settings.down_windows:
        start = _occupy_outside_downtime(machine, start, height, settings, board)
    elif board is not None:
        start = board.reserve(start)
    print_end = start + timedelta(minutes=hours_to_minutes_up(print_hours(technology, height)))
    occupied_end = start + timedelta(
        minutes=hours_to_minutes_up(occupancy_hours(technology, height, settings.cooldown_basis))
    )
    unload = snap_to_operator_window(occupied_end)
    if board is not None:
        unload = board.reserve(unload)
    units = list(cursor.unit_free)
    units[unit_index] = unload + timedelta(minutes=hours_to_minutes_up(cursor.cool_hours))
    updated = _Cursor(machine, material, unload, units, cursor.cool_hours)
    return _Timed(changeover_start, changeover_end, start, print_end, unload, units[unit_index], updated)


def _chunk_take(cursor: _Cursor, order: Order, qty: int, settings: PlanSettings) -> tuple[int, float] | None:
    packed = _pack(order, qty, [], cursor, settings)
    if packed is None:
        return None
    pieces, height, _fill = packed
    took = sum(count for piece, count in pieces if piece.order_id == order.order_id)
    if took < 1:
        return None
    return took, height


def _dedicated_chunks(
    cursor: _Cursor,
    order: Order,
    qty: int,
    settings: PlanSettings,
    board: OperatorBoard | None = None,
) -> list[tuple[datetime, int]] | None:
    """Each build's parts-ready time and how many pieces of `order` it holds.

    When the operator board is active, reservations are simulated on a copy.
    The real board is not changed until a build is committed.
    """

    clone = cursor.clone()
    simulated = board.clone() if board is not None and board.active else None
    left = qty
    chunks: list[tuple[datetime, int]] = []
    known = _chunk_take(clone, order, left, settings)
    if known is None:
        return None
    took, height = known
    steps = 0
    while left > 0:
        steps += 1
        if steps > qty + 2:
            return None
        if left < took:
            known = _chunk_take(clone, order, left, settings)
            if known is None:
                return None
            took, height = known
        use = min(took, left)
        timed = _apply(clone, order.material, height, settings, simulated)
        clone = timed.cursor
        chunks.append((timed.parts_ready, use))
        left -= use
    return chunks or None


def _dedicated_ready(
    cursor: _Cursor,
    order: Order,
    qty: int,
    settings: PlanSettings,
    board: OperatorBoard | None = None,
) -> datetime | None:
    """Parts-ready time if this machine runs the remaining quantity and nothing else."""

    chunks = _dedicated_chunks(cursor, order, qty, settings, board)
    if not chunks:
        return None
    return max(ready for ready, _count in chunks)


def _dedicated_packed(cursor: _Cursor, order: Order, qty: int, settings: PlanSettings) -> datetime | None:
    """Packed time on a free bench. Parts-ready before the due time is not enough."""

    chunks = _dedicated_chunks(cursor, order, qty, settings)
    if not chunks:
        return None
    first = min(ready for ready, _count in chunks)
    last = max(ready for ready, _count in chunks)
    return packed_by_free_bench(first, last, order, cursor.machine.technology)


def _reason(
    seed: Order,
    pool_name: str,
    machine: Machine,
    feasible: list[Machine],
    candidates: list[tuple[datetime, Machine]],
    skipped: list[str],
    pieces: list[tuple[Order, int]],
    height: float,
    timed: _Timed,
    settings: PlanSettings,
    machines: tuple[Machine, ...],
) -> str:
    slack = _slack(seed, seed.qty, machines, settings)
    if seed.due < PLAN_START:
        rank = "already past due"
    else:
        rank = f"slack {slack:.1f} h"
    sentences = [
        (
            f"{seed.order_id} ({seed.priority}) is the next {pool_name} order under "
            f"rush_policy {settings.rush_policy} ({rank})."
        )
    ]
    if len(feasible) == 1:
        sentences.append(f"{machine.machine_id} is its only feasible machine.")
    else:
        listed = ", ".join(
            f"{item.machine_id} unloads {_clock(moment)}"
            for moment, item in sorted(candidates, key=lambda pair: (pair[0], pair[1].machine_id))
        )
        sentences.append(f"Earliest finish is {machine.machine_id} among {listed}.")
    if skipped:
        sentences.append("Held back: " + "; ".join(skipped) + ".")
    sentences.append(
        (
            f"Height {height:.0f} mm, print {print_hours(machine.technology, height):.2f} h, "
            f"machine occupied {occupancy_hours(machine.technology, height, settings.cooldown_basis):.2f} h, "
            f"unload {_clock(timed.unload)}, due {_clock(seed.due)}."
        )
    )
    if timed.parts_ready > seed.due:
        late = (timed.parts_ready - seed.due).total_seconds() / 3600
        cooling = ""
        if timed.cursor.cool_hours > 0:
            cooling = f" (unload {_clock(timed.unload)} plus {timed.cursor.cool_hours:g} h cooling)"
        sentences.append(f"Parts are ready {_clock(timed.parts_ready)}{cooling}, {late:.2f} h after the due time.")
    elif timed.parts_ready > HORIZON_END:
        sentences.append("Parts are ready after the Saturday horizon.")
    extras = [f"{order.order_id}:{count}" for order, count in pieces if order.order_id != seed.order_id]
    if extras:
        sentences.append(
            "Also in this build: "
            + ", ".join(extras)
            + ". Each of those orders finishes here, or the split removes one of its later builds."
        )
    else:
        sentences.append("No other waiting part fit in this build at this height.")
    if timed.changeover_start is not None and timed.changeover_end is not None:
        sentences.append(
            f"Changeover {_clock(timed.changeover_start)} to {_clock(timed.changeover_end)} before the start."
        )
    return " ".join(sentences)


def _render(
    settings: PlanSettings,
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
    builds: tuple[Build, ...],
    unscheduled: tuple[tuple[str, str], ...],
) -> str:
    dispatch = (
        f"Dispatch  rush_policy={settings.rush_policy}  packing_density={settings.packing_density:g}  "
        f"orientation_policy={settings.orientation_policy}  sls_cooldown={settings.cooldown_basis}"
    )
    if settings.operators is not None and settings.handling_minutes > 0:
        dispatch += f"  operators={settings.operators}  handling_minutes={settings.handling_minutes}"
    lines = [
        dispatch,
        (
            "Objective: weight × (1 h + min(late hours, 24 h) + 0.05 × hours past 24). On time scores 0. "
            "Lateness is parts-ready versus due. MJF parts are ready at unload plus the off-machine cool. "
            "SLS cool-down is already inside the occupancy, so those parts are ready at unload."
        ),
        "",
        _conflict_report(machines, orders, overrides, settings, builds),
        "",
        f"Builds ({len(builds)})",
    ]
    lines.extend(_build_lines(builds))
    lines.append("")
    lines.append("Machine gantt, one mark per 4 h from Monday 08:00. # busy, . idle.")
    lines.extend(_gantt(machines, builds))
    lines.append("")
    if unscheduled:
        lines.append("Not scheduled (kept)")
        for order_id, reason in unscheduled:
            lines.append(f"{order_id}  {reason}")
    else:
        lines.append("Every order was scheduled.")
    lines.append("")
    lines.append(_spill_text(builds))
    if settings.use_alternatives:
        lines.append("")
        lines.extend(_alternative_lines(orders, overrides))
    lines.append("")
    lines.append(_machine_summary(machines, builds))
    return "\n".join(lines)


def _conflict_report(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
    settings: PlanSettings,
    builds: tuple[Build, ...],
) -> str:
    """A/B/C for an order that fits one machine and a second order that also wants it.

    The three options ignore every other order. The sum scores only this pair.
    """

    cursors = _init_cursors(machines, overrides)
    sections: list[str] = []
    for unique in orders:
        feasible = _feasible(unique, machines)
        if len(feasible) != 1:
            continue
        only = feasible[0]
        rivals = []
        for order in orders:
            if order.order_id == unique.order_id:
                continue
            homes = _feasible(order, machines)
            if only.machine_id not in {machine.machine_id for machine in homes}:
                continue
            if len(homes) < 2:
                continue
            rivals.append(order)
        if not rivals:
            continue
        rival = min(rivals, key=lambda order: (_slack(order, order.qty, machines, settings), order.order_id))
        alt_homes = [machine for machine in _feasible(rival, machines) if machine.machine_id != only.machine_id]
        alt = min(
            alt_homes,
            key=lambda machine: (
                _dedicated_ready(_cursor_for(cursors, machine.machine_id), rival, rival.qty, settings)
                or datetime.max,
                machine.machine_id,
            ),
        )
        option_a = _run_sequence(_cursor_for(cursors, only.machine_id), (rival, unique), settings, "A")
        option_b_unique = _run_sequence(_cursor_for(cursors, only.machine_id), (unique,), settings, "B")
        option_b_rival = _run_sequence(_cursor_for(cursors, alt.machine_id), (rival,), settings, "B")
        option_c = _run_sequence(_cursor_for(cursors, only.machine_id), (unique, rival), settings, "C")
        scored = (
            ("A", option_a, _pair_score((rival, unique), option_a)),
            ("B", option_b_unique + option_b_rival, _pair_score((unique, rival), option_b_unique + option_b_rival)),
            ("C", option_c, _pair_score((unique, rival), option_c)),
        )
        winner = min(scored, key=lambda item: (item[2], item[0]))
        lines = [
            (
                f"Conflict on {only.machine_id}: {unique.order_id} fits only this machine. "
                f"{rival.order_id} also fits it and can use {alt.machine_id}. "
                "Times below ignore every other order."
            )
        ]
        for label, simulated, score in scored:
            lines.append(f"Option {label}  Score {score:.2f}")
            lines.extend(_option_blurb(label, unique, rival, only, alt))
            for build in simulated:
                lines.append(
                    f"  {build.machine_id}  height {build.height_mm:.0f} mm  "
                    f"{_clock(build.start)} -> {_clock(build.unload)}  {_contents(build)}"
                )
        lines.append(
            f"Lowest weighted sum is option {winner[0]} ({winner[2]:.2f}). "
            "weight × (1 h + min(late hours, 24 h) + 0.05 × hours past 24), on time scores 0. "
            "The sum only scores this pair. It does not count the other jobs the second machine would have run."
        )
        lines.append(_plan_match(builds, unique, rival, only.machine_id, alt.machine_id, settings))
        sections.append("\n".join(lines))
    if not sections:
        return "No machine is the only home of one order and also wanted by an order that can go elsewhere."
    return "\n\n".join(sections)


def _option_blurb(label: str, unique: Order, rival: Order, only: Machine, alt: Machine) -> list[str]:
    if label == "A":
        return [f"  {rival.order_id} first on {only.machine_id}, then {unique.order_id} on the same machine."]
    if label == "B":
        return [
            f"  {unique.order_id} on {only.machine_id}. {rival.order_id} on {alt.machine_id} instead."
        ]
    return [f"  {unique.order_id} first on {only.machine_id}, then {rival.order_id} waits for the same machine."]


def _run_sequence(cursor: _Cursor, sequence: tuple[Order, ...], settings: PlanSettings, label: str) -> list[Build]:
    clone = cursor.clone()
    builds: list[Build] = []
    for order in sequence:
        left = order.qty
        while left > 0:
            packed = _pack(order, left, [], clone, settings)
            if packed is None:
                break
            pieces, height, fill = packed
            took = sum(count for piece, count in pieces if piece.order_id == order.order_id)
            if took < 1:
                break
            timed = _apply(clone, order.material, height, settings)
            builds.append(
                Build(
                    build_id=f"{label}{len(builds) + 1}",
                    machine_id=clone.machine.machine_id,
                    technology=clone.machine.technology,
                    material=order.material,
                    contents=tuple((piece.order_id, count) for piece, count in pieces),
                    reason="Counterfactual for the machine conflict. Other orders are not in this option.",
                    height_mm=height,
                    fill_ratio=fill,
                    changeover_start=timed.changeover_start,
                    changeover_end=timed.changeover_end,
                    start=timed.start,
                    print_end=timed.print_end,
                    unload=timed.unload,
                    parts_ready=timed.parts_ready,
                )
            )
            clone = timed.cursor
            left -= took
    return builds


def _pair_score(pair: tuple[Order, ...], builds: list[Build]) -> float:
    rows: list[tuple[str, float]] = []
    for order in pair:
        owned = [build.parts_ready for build in builds if build.parts_ready and _has(build, order.order_id)]
        if not owned:
            rows.append((order.priority, 1e6))
            continue
        rows.append((order.priority, _late_hours(max(owned), order.due)))
    return total_score(rows)


def _plan_match(
    builds: tuple[Build, ...],
    unique: Order,
    rival: Order,
    only_id: str,
    alt_id: str,
    settings: PlanSettings,
) -> str:
    unique_builds = [build for build in builds if _has(build, unique.order_id)]
    rival_builds = [build for build in builds if _has(build, rival.order_id)]
    if not unique_builds or not rival_builds:
        return "This plan does not place both orders."
    first_unique = min(unique_builds, key=lambda build: build.start or datetime.max)
    first_rival = min(rival_builds, key=lambda build: build.start or datetime.max)
    if first_rival.machine_id == only_id and first_unique.machine_id == only_id and (first_rival.start or datetime.max) < (first_unique.start or datetime.max):
        match = "A"
    elif first_unique.machine_id == only_id and first_rival.machine_id == alt_id:
        match = "B"
    elif first_unique.machine_id == only_id and first_rival.machine_id == only_id and (first_unique.start or datetime.max) <= (first_rival.start or datetime.max):
        match = "C"
    else:
        match = "neither A, B, nor C"
    if match in {"A", "B", "C"}:
        followed = f"Same machines as option {match}."
    else:
        followed = "Not the same machine split as A, B, or C."
    return (
        f"This plan (rush_policy {settings.rush_policy}) places {unique.order_id} on "
        f"{first_unique.machine_id} at {_clock(first_unique.start)} and {rival.order_id} on "
        f"{first_rival.machine_id} at {_clock(first_rival.start)}. {followed} "
        "Other orders may use those machines before these two."
    )


def _build_lines(builds: tuple[Build, ...]) -> list[str]:
    lines = [f"{'build':<6} {'machine':<8} {'start':<16} {'unload':<16} {'H':>6}  contents"]
    grouped: dict[str, list[Build]] = {}
    for build in builds:
        grouped.setdefault(build.machine_id, []).append(build)
    for machine_id in sorted(grouped):
        for build in sorted(grouped[machine_id], key=lambda item: item.start or datetime.max):
            height = f"{build.height_mm:.0f}" if build.height_mm is not None else "-"
            start = _clock(build.start) if build.start else "-"
            unload = _clock(build.unload) if build.unload else "-"
            lines.append(f"{build.build_id:<6} {build.machine_id:<8} {start:<16} {unload:<16} {height:>6}  {_contents(build)}")
            lines.append(f"       {build.reason}")
    return lines


def _gantt(machines: tuple[Machine, ...], builds: tuple[Build, ...]) -> list[str]:
    slot = timedelta(hours=4)
    count = int((HORIZON_END - PLAN_START).total_seconds() // slot.total_seconds())
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
    widths = (6, 6, 6, 6, 6, 3)
    lines = ["        " + "".join(name.ljust(width) for name, width in zip(names, widths))]
    for machine in machines:
        row = ["."] * count
        for build in builds:
            if build.machine_id != machine.machine_id or build.start is None or build.unload is None:
                continue
            start = build.changeover_start or build.start
            for index in range(count):
                slot_start = PLAN_START + slot * index
                slot_end = slot_start + slot
                if start < slot_end and build.unload > slot_start:
                    row[index] = "#"
            if build.unload > HORIZON_END and row:
                row[-1] = "+"
        lines.append(f"{machine.machine_id:<8}{''.join(row)}")
    return lines


def _machine_summary(machines: tuple[Machine, ...], builds: tuple[Build, ...]) -> str:
    parts = []
    for machine in machines:
        count = sum(1 for build in builds if build.machine_id == machine.machine_id)
        parts.append(f"{machine.machine_id} {count}")
    return "Builds per machine: " + ", ".join(parts) + "."


def _init_cursors(machines: tuple[Machine, ...], overrides: Overrides) -> list[_Cursor]:
    cursors: list[_Cursor] = []
    for machine in machines:
        initial = overrides.machine_initial.get(machine.machine_id)
        free = initial.free_at if initial is not None else PLAN_START
        if machine.technology == "MJF":
            units = MJF_BUILD_UNITS if initial is None or initial.build_units is None else initial.build_units
            cool = (
                MJF_OFF_MACHINE_COOL_HOURS
                if initial is None or initial.off_machine_cool_hours is None
                else initial.off_machine_cool_hours
            )
        else:
            units = 1
            cool = 0.0
        cursors.append(_Cursor(machine, machine.material_loaded, free, [free for _ in range(units)], cool))
    return cursors


def _substitute(orders: tuple[Order, ...], overrides: Overrides) -> tuple[Order, ...]:
    """Use the first offered material. The report says the customer must confirm."""

    updated: list[Order] = []
    for order in orders:
        offers = overrides.alternatives.get(order.order_id, ())
        if not offers:
            updated.append(order)
            continue
        offer = offers[0]
        updated.append(replace(order, material=offer.material, allowed_technology=(offer.tech,)))
    return tuple(updated)


def _alternative_lines(orders: tuple[Order, ...], overrides: Overrides) -> list[str]:
    lines = ["Customer confirmation is required for these substitutions:"]
    for order in orders:
        offers = overrides.alternatives.get(order.order_id, ())
        if not offers:
            continue
        offer = offers[0]
        if order.material == offer.material and offer.tech in order.allowed_technology:
            lines.append(f"{order.order_id}  {offer.tech} / {offer.material}")
    if len(lines) == 1:
        lines.append("No order had an offer in overrides.")
    return lines


def _spill_text(builds: tuple[Build, ...]) -> str:
    spilled = [
        build
        for build in builds
        if build.parts_ready is not None and build.parts_ready > HORIZON_END
    ]
    if not spilled:
        return "Every scheduled build is ready by Saturday 2027-01-16 20:00."
    lines = [
        "This does not finish inside the week. The horizon is Saturday 2027-01-16 20:00.",
        "Work that spills past that horizon:",
    ]
    for build in spilled:
        lines.append(
            f"  {build.build_id}  {build.machine_id}  ready {_clock(build.parts_ready)}  {_contents(build)}"
        )
    return "\n".join(lines)


def _kept_fill(remaining_qty: int, added: int, per_build: int) -> int:
    """Keep filler only when this build finishes the order or drops a later build.

    A one-part scrap of a large order does neither: the last part is still as
    late as if those parts had stayed together.
    """

    if added <= 0 or per_build < 1:
        return 0
    if added >= remaining_qty:
        return remaining_qty
    kept_builds = (remaining_qty + per_build - 1) // per_build
    rest_builds = (remaining_qty - added + per_build - 1) // per_build
    if rest_builds < kept_builds:
        return added
    return 0


def is_long_exclusive(order: Order, machines: tuple[Machine, ...], settings: PlanSettings) -> bool:
    """One part, one machine, occupancy at least LONG_BUILD_HOURS. Not an order id."""

    if order.qty != 1:
        return False
    feasible = _feasible(order, machines)
    if len(feasible) != 1:
        return False
    hours = minimum_occupancy_hours(
        order,
        feasible[0],
        settings.orientation_policy,
        settings.packing_density,
    )
    return hours is not None and hours + 1e-9 >= LONG_BUILD_HOURS


def _without_long_exclusive(
    pool: list[Order],
    open_orders: list[Order],
    machines: tuple[Machine, ...],
    settings: PlanSettings,
) -> list[Order]:
    if settings.rush_policy != "yield_long":
        return pool
    hogs = [order for order in open_orders if is_long_exclusive(order, machines, settings)]
    if not hogs:
        return pool
    hog_ids = {order.order_id for order in hogs}
    hog_machines = {
        _feasible(order, machines)[0].machine_id
        for order in hogs
        if len(_feasible(order, machines)) == 1
    }
    someone_else = any(
        order.order_id not in hog_ids
        and any(machine.machine_id in hog_machines for machine in _feasible(order, machines))
        for order in open_orders
    )
    if not someone_else:
        return pool
    kept = [order for order in pool if order.order_id not in hog_ids]
    return kept or pool


def _prefer_shared_machines(
    candidates: list[tuple[datetime, Machine]],
    seed: Order,
    open_orders: list[Order],
    machines: tuple[Machine, ...],
    settings: PlanSettings,
) -> list[tuple[datetime, Machine]]:
    """alt_machine: do not take the only machine of a long one-part order.

    Other exclusive orders (a material that fits on one machine only) do not
    count. If they did, every candidate would be somebody's only machine and
    the order would stay on the earliest one.
    """

    if settings.rush_policy != "alt_machine" or len(candidates) < 2:
        return candidates
    hog_machines = {
        _feasible(order, machines)[0].machine_id
        for order in open_orders
        if order.order_id != seed.order_id and is_long_exclusive(order, machines, settings)
    }
    if not hog_machines:
        return candidates
    shared = [(ready, machine) for ready, machine in candidates if machine.machine_id not in hog_machines]
    return shared or candidates


def _feasible(order: Order, machines: tuple[Machine, ...]) -> list[Machine]:
    found: list[Machine] = []
    for machine in machines:
        if machine.technology not in order.allowed_technology:
            continue
        if order.material not in machine.materials_supported:
            continue
        if not fitting_orientations(order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, machine):
            continue
        found.append(machine)
    return found


def _slack(order: Order, qty: int, machines: tuple[Machine, ...], settings: PlanSettings) -> float:
    """Lower means more urgent. The full quantity is used so a remainder does not change rank.

    Already past due sorts first. Decision 5: the last-part chain, not total/3.
    """

    feasible = _feasible(order, machines)
    if not feasible or qty < 1:
        return 1e12
    if order.due < PLAN_START:
        return -1e15
    labour = min(estimate_labour(order, machine.technology).last_part_chain_minutes for machine in feasible)
    hours: list[float] = []
    for machine in feasible:
        occ = minimum_occupancy_hours(order, machine, settings.orientation_policy, settings.packing_density)
        if occ is not None:
            hours.append(occ)
    if not hours:
        return 1e12
    latest = order.due - timedelta(minutes=labour)
    bonus = PRIORITY_BONUS_HOURS.get(order.priority, 0.0)
    return (latest - PLAN_START).total_seconds() / 3600 - min(hours) - bonus


def _savable(
    order: Order,
    qty: int,
    cursors: list[_Cursor],
    open_orders: list[Order],
    remaining: dict[str, int],
    machines: tuple[Machine, ...],
    settings: PlanSettings,
) -> bool:
    for machine in _feasible(order, machines):
        cursor = _cursor_for(cursors, machine.machine_id)
        if _blocked_owner(order, qty, cursor, open_orders, remaining, machines, settings) is not None:
            continue
        packed = _dedicated_packed(cursor, order, qty, settings)
        if packed is not None and packed <= order.due:
            return True
    return False


def _blocked_owner(
    seed: Order,
    qty: int,
    cursor: _Cursor,
    open_orders: list[Order],
    remaining: dict[str, int],
    machines: tuple[Machine, ...],
    settings: PlanSettings,
) -> str | None:
    """An order that fits only this machine and would miss its due after one build of `seed`.

    The machine is not locked for the whole week. A build is refused only when
    the owner can still finish now and could not finish after this build.
    `asap` does not refuse.
    """

    if settings.rush_policy != "defer":
        return None
    machine_id = cursor.machine.machine_id
    live: list[Order] = []
    for order in open_orders:
        if order.order_id == seed.order_id or order.order_id not in remaining:
            continue
        feasible = _feasible(order, machines)
        if len(feasible) != 1 or feasible[0].machine_id != machine_id:
            continue
        packed = _dedicated_packed(cursor, order, remaining[order.order_id], settings)
        if packed is not None and packed <= order.due:
            live.append(order)
    if not live:
        return None
    after = _cursor_after_one(cursor, seed, qty, settings)
    if after is None:
        return None
    for order in live:
        later = _dedicated_packed(after, order, remaining[order.order_id], settings)
        if later is None or later > order.due:
            return order.order_id
    return None


def _cursor_after_one(cursor: _Cursor, order: Order, qty: int, settings: PlanSettings) -> _Cursor | None:
    packed = _pack(order, qty, [], cursor, settings)
    if packed is None:
        return None
    pieces, height, _fill = packed
    took = sum(count for piece, count in pieces if piece.order_id == order.order_id)
    if took < 1:
        return None
    return _apply(cursor, order.material, height, settings).cursor


def _cursor_for(cursors: list[_Cursor], machine_id: str) -> _Cursor:
    for cursor in cursors:
        if cursor.machine.machine_id == machine_id:
            return cursor
    raise KeyError(machine_id)


def _replace_cursor(cursors: list[_Cursor], updated: _Cursor) -> list[_Cursor]:
    return [updated if cursor.machine.machine_id == updated.machine.machine_id else cursor for cursor in cursors]


def _bbox_mm3(order: Order) -> float:
    return order.bbox_x_mm * order.bbox_y_mm * order.bbox_z_mm


def _has(build: Build, order_id: str) -> bool:
    return any(oid == order_id for oid, _count in build.contents)


def _contents(build: Build) -> str:
    return "; ".join(f"{order_id}:{count}" for order_id, count in build.contents)


def _late_hours(unload: datetime, due: datetime) -> float:
    if unload <= due:
        return 0.0
    return (unload - due).total_seconds() / 3600


def _clock(moment: datetime | None) -> str:
    if moment is None:
        return "-"
    return f"{moment:%Y-%m-%d %H:%M}"
