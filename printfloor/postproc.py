"""Technician calendar. Parts are not packed before they are ready.

Three technicians, 08:00–17:00, lunch 12:00–13:00. A block stays inside one
shift segment. Dye is one 60-minute batch per 200 parts and occupies one
technician. QC is 10 minutes after that order's parts are finished.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from printfloor.config import (
    COURIER_COLLECT,
    DEPOWDER_MINUTES,
    DEPOWDER_TECHS,
    DYE_BATCH_MAX_PARTS,
    DYE_BATCH_MINUTES,
    DYE_FINISH_NAME,
    FINISH_ADDED_MINUTES_PER_PART,
    PLATFORM_TECHS,
    POST_TASK_CHUNK_MINUTES,
    PRIORITY_WEIGHTS,
    QC_PACK_MINUTES_PER_ORDER,
    SUPPORT_REMOVAL_MINUTES,
    TECHNICIAN_COUNT,
    TECHNICIAN_SHIFT_END,
    WORKING_WEEKDAYS,
)
from printfloor.models import Build, Order, PostTask
from printfloor.timing import place_atomic_block, snap_to_technician


@dataclass(frozen=True)
class OrderOutcome:
    order_id: str
    priority: str
    due: datetime
    parts_ready: datetime | None
    packed_at: datetime | None
    late_hours: float
    kind: str
    ships_on: datetime | None
    technician_gap: bool


@dataclass(frozen=True)
class PackResult:
    outcomes: tuple[OrderOutcome, ...]
    tasks: tuple[PostTask, ...]


class _Calendar:
    def __init__(self) -> None:
        self.busy: list[list[tuple[datetime, datetime]]] = [[] for _ in range(TECHNICIAN_COUNT)]

    def book(self, ready: datetime, minutes: int, order_id: str, step: str, parts: int) -> PostTask:
        best: tuple[datetime, int, datetime] | None = None
        for index in range(TECHNICIAN_COUNT):
            start, end = self._find(index, ready, minutes)
            if best is None or (start, index) < (best[0], best[1]):
                best = (start, index, end)
        assert best is not None
        start, index, end = best
        self.busy[index].append((start, end))
        return PostTask(f"T{index + 1}", start, end, order_id, step, parts, minutes)

    def _find(self, index: int, ready: datetime, minutes: int) -> tuple[datetime, datetime]:
        cursor = ready
        for _ in range(500):
            start, end = place_atomic_block(cursor, minutes)
            hit = self._overlap_end(index, start, end)
            if hit is None:
                return start, end
            cursor = hit if hit > cursor else cursor + timedelta(minutes=1)
        raise RuntimeError(f"no technician slot for {minutes} min at {ready}")

    def _overlap_end(self, index: int, start: datetime, end: datetime) -> datetime | None:
        hit: datetime | None = None
        for busy_start, busy_end in self.busy[index]:
            if start < busy_end and end > busy_start:
                if hit is None or busy_end > hit:
                    hit = busy_end
        return hit


def pack_orders(
    orders: tuple[Order, ...],
    builds: tuple[Build, ...],
    dye_pooling: str = "off",
) -> PackResult:
    """Pack every order that has builds. Lateness is packed time versus due."""

    scheduled = [order for order in orders if _qty_in_builds(order.order_id, builds) > 0]
    packed, tasks = _run(tuple(scheduled), builds, dye_pooling)
    outcomes: list[OrderOutcome] = []
    for order in orders:
        ready = _parts_ready(order.order_id, builds)
        done = packed.get(order.order_id)
        if done is None:
            outcomes.append(
                OrderOutcome(order.order_id, order.priority, order.due, ready, None, 0.0, "unscheduled", None, False)
            )
            continue
        late = _hours(done, order.due)
        gap = _gap(ready, done, order.due)
        kind = "on_time"
        if late > 1e-9:
            alone_at, _alone_tasks = _run((order,), builds, "off")
            alone = alone_at[order.order_id]
            if ready is not None and ready > order.due:
                kind = "print"
            elif gap:
                kind = "labour"
            elif alone > order.due:
                kind = "print"
            else:
                kind = "labour"
        outcomes.append(
            OrderOutcome(
                order.order_id,
                order.priority,
                order.due,
                ready,
                done,
                late,
                kind,
                _ships(done),
                gap,
            )
        )
    return PackResult(tuple(outcomes), tasks)


def _run(
    orders: tuple[Order, ...],
    builds: tuple[Build, ...],
    dye_pooling: str,
) -> tuple[dict[str, datetime], tuple[PostTask, ...]]:
    calendar = _Calendar()
    tasks: list[PostTask] = []
    prep_end: dict[str, datetime] = {}
    dye_qty: dict[str, int] = {}
    ranked = sorted(orders, key=lambda order: (-PRIORITY_WEIGHTS[order.priority], order.due, order.order_id))
    for order in ranked:
        ends: list[datetime] = []
        order_builds = [build for build in builds if _qty_in_build(order.order_id, build) > 0 and build.parts_ready]
        for build in sorted(order_builds, key=lambda item: item.parts_ready or item.start or order.due):
            qty = _qty_in_build(order.order_id, build)
            assert build.parts_ready is not None
            first, second = _prep_blocks(build.technology, qty, order.finish)
            wave = build.parts_ready
            if first:
                placed = [_book(calendar, tasks, wave, block, order.order_id) for block in first]
                wave = max(task.end for task in placed)
            if second:
                placed = [_book(calendar, tasks, wave, block, order.order_id) for block in second]
                wave = max(task.end for task in placed)
            ends.append(wave)
        if not ends:
            continue
        prep_end[order.order_id] = max(ends)
        if order.finish == DYE_FINISH_NAME:
            dye_qty[order.order_id] = _qty_in_builds(order.order_id, builds)
    dye_done = _dye(calendar, tasks, ranked, prep_end, dye_qty, dye_pooling)
    packed: dict[str, datetime] = {}
    for order in ranked:
        if order.order_id not in prep_end:
            continue
        ready = dye_done.get(order.order_id, prep_end[order.order_id])
        qty = _qty_in_builds(order.order_id, builds)
        task = _book(calendar, tasks, ready, ("qc", qty, QC_PACK_MINUTES_PER_ORDER), order.order_id)
        packed[order.order_id] = task.end
    return packed, tuple(tasks)


def _dye(
    calendar: _Calendar,
    tasks: list[PostTask],
    ranked: list[Order],
    prep_end: dict[str, datetime],
    dye_qty: dict[str, int],
    dye_pooling: str,
) -> dict[str, datetime]:
    done: dict[str, datetime] = {}
    if dye_pooling != "on":
        for order in ranked:
            left = dye_qty.get(order.order_id, 0)
            if left <= 0:
                continue
            cursor = prep_end[order.order_id]
            while left > 0:
                batch = min(DYE_BATCH_MAX_PARTS, left)
                task = _book(calendar, tasks, cursor, ("dye", batch, DYE_BATCH_MINUTES), order.order_id)
                cursor = task.end
                left -= batch
            done[order.order_id] = cursor
        return done
    pending: list[list[object]] = [
        [prep_end[order_id], order_id, qty] for order_id, qty in dye_qty.items() if qty > 0
    ]
    while any(int(item[2]) > 0 for item in pending):
        pending = [item for item in pending if int(item[2]) > 0]
        pending.sort(key=lambda item: (item[0], item[1]))
        start_ready = pending[0][0]
        assert isinstance(start_ready, datetime)
        space = DYE_BATCH_MAX_PARTS
        taken: list[tuple[str, int]] = []
        for item in pending:
            ready = item[0]
            if not isinstance(ready, datetime) or ready > start_ready or space <= 0:
                continue
            order_id = str(item[1])
            take = min(space, int(item[2]))
            taken.append((order_id, take))
            item[2] = int(item[2]) - take
            space -= take
        names = ",".join(order_id for order_id, _count in taken)
        parts = sum(count for _order_id, count in taken)
        task = _book(calendar, tasks, start_ready, ("dye", parts, DYE_BATCH_MINUTES), names)
        task = PostTask(task.technician_id, task.start, task.end, names, task.step, task.parts, task.minutes)
        tasks[-1] = task
        for item in pending:
            if int(item[2]) > 0 and isinstance(item[0], datetime) and item[0] <= start_ready:
                item[0] = task.end
            if int(item[2]) == 0:
                done[str(item[1])] = task.end
    return done


def _book(
    calendar: _Calendar,
    tasks: list[PostTask],
    ready: datetime,
    block: tuple[str, int, int],
    order_id: str,
) -> PostTask:
    step, parts, minutes = block
    task = calendar.book(snap_to_technician(ready), minutes, order_id, step, parts)
    tasks.append(task)
    return task


def _prep_blocks(technology: str, qty: int, finish: str) -> tuple[list[tuple[str, int, int]], list[tuple[str, int, int]]]:
    if technology in PLATFORM_TECHS:
        base = SUPPORT_REMOVAL_MINUTES
        name = "support"
    elif technology in DEPOWDER_TECHS:
        base = DEPOWDER_MINUTES
        name = "depowder"
    else:
        raise ValueError(f"no post-processing step for technology {technology!r}")
    if finish == "Sanded + painted":
        return _chunk(name, base * qty, qty), [("paint", 1, FINISH_ADDED_MINUTES_PER_PART[finish]) for _ in range(qty)]
    if finish == DYE_FINISH_NAME:
        return _chunk(name, base * qty, qty), []
    if finish not in FINISH_ADDED_MINUTES_PER_PART:
        raise ValueError(f"unknown finish {finish!r}")
    per = base + FINISH_ADDED_MINUTES_PER_PART[finish]
    label = name if FINISH_ADDED_MINUTES_PER_PART[finish] == 0 else "finish"
    return _chunk(label, per * qty, qty), []


def _chunk(step: str, minutes: int, parts: int) -> list[tuple[str, int, int]]:
    if minutes <= 0 or parts <= 0:
        return []
    blocks: list[tuple[str, int, int]] = []
    left_minutes = minutes
    left_parts = parts
    while left_minutes > 0:
        take = min(POST_TASK_CHUNK_MINUTES, left_minutes)
        if left_minutes == take:
            part_take = left_parts
        else:
            part_take = max(1, int(round(parts * take / minutes)))
            part_take = min(part_take, left_parts)
        blocks.append((step, part_take, take))
        left_minutes -= take
        left_parts -= part_take
    if left_parts > 0 and blocks:
        step_name, part_count, block_minutes = blocks[-1]
        blocks[-1] = (step_name, part_count + left_parts, block_minutes)
    return blocks


def _qty_in_build(order_id: str, build: Build) -> int:
    return sum(count for oid, count in build.contents if oid == order_id)


def _qty_in_builds(order_id: str, builds: tuple[Build, ...]) -> int:
    return sum(_qty_in_build(order_id, build) for build in builds)


def _parts_ready(order_id: str, builds: tuple[Build, ...]) -> datetime | None:
    moments = [build.parts_ready for build in builds if build.parts_ready and _qty_in_build(order_id, build) > 0]
    if not moments:
        return None
    return max(moments)


def _hours(done: datetime, due: datetime) -> float:
    if done <= due:
        return 0.0
    return (done - due).total_seconds() / 3600


def _gap(ready: datetime | None, packed: datetime, due: datetime) -> bool:
    if ready is None or packed <= due or ready > due:
        return False
    return ready.time() > TECHNICIAN_SHIFT_END


def _ships(packed: datetime) -> datetime:
    if packed.time() <= COURIER_COLLECT and packed.weekday() in WORKING_WEEKDAYS:
        return datetime.combine(packed.date(), COURIER_COLLECT)
    cursor = packed + timedelta(days=1)
    for _ in range(8):
        if cursor.weekday() in WORKING_WEEKDAYS:
            return datetime.combine(cursor.date(), COURIER_COLLECT)
        cursor += timedelta(days=1)
    return datetime.combine(cursor.date(), COURIER_COLLECT)
