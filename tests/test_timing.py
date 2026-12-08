"""Clock placement rounds up. The print formula itself stays exact."""

from __future__ import annotations

from datetime import datetime, timedelta

from printfloor.models import Machine, MachineInitial, Order
from printfloor.timing import (
    add_technician_minutes,
    assign_atomic_blocks,
    earliest_alone_finish,
    estimate_labour,
    hours_to_minutes_up,
    occupancy_hours,
    place_atomic_block,
    print_hours,
    snap_to_operator_window,
    snap_to_technician,
)


def test_formulas_stay_exact_and_placement_rounds_up():
    assert print_hours("SLA", 96) == 8.68
    assert print_hours("DLP", 62) == 1.74
    assert print_hours("SLS", 280) == 30
    assert print_hours("MJF", 100) == 8.5
    assert occupancy_hours("SLS", 280, "full") == 60
    assert occupancy_hours("SLS", 280, "excl_warmup") == 58
    assert hours_to_minutes_up(8.68) == 521
    assert hours_to_minutes_up(30) == 1800


def test_operator_window_snaps_forward():
    monday = datetime(2027, 1, 11, 3, 0)
    assert monday.weekday() == 0
    assert snap_to_operator_window(monday) == datetime(2027, 1, 11, 8, 0)
    assert snap_to_operator_window(datetime(2027, 1, 11, 20, 30)) == datetime(2027, 1, 12, 8, 0)
    assert snap_to_operator_window(datetime(2027, 1, 11, 20, 0)) == datetime(2027, 1, 11, 20, 0)
    # 19:00 + 8 h lands at 03:00, which unloads at 08:00.
    assert snap_to_operator_window(datetime(2027, 1, 12, 3, 0)) == datetime(2027, 1, 12, 8, 0)


def test_splittable_work_can_stop_for_lunch_but_an_atomic_block_cannot():
    start = datetime(2027, 1, 11, 11, 30)
    assert add_technician_minutes(start, 60) == datetime(2027, 1, 11, 13, 30)
    placed_start, placed_end = place_atomic_block(start, 60)
    assert (placed_start, placed_end) == (datetime(2027, 1, 11, 13, 0), datetime(2027, 1, 11, 14, 0))
    assert snap_to_technician(datetime(2027, 1, 11, 12, 15)) == datetime(2027, 1, 11, 13, 0)
    assert snap_to_technician(datetime(2027, 1, 17, 10, 0)) == datetime(2027, 1, 18, 8, 0)


def test_at_most_three_technicians_work_at_once():
    blocks = assign_atomic_blocks(datetime(2027, 1, 11, 8, 0), [60, 60, 60, 60], technicians=3)
    assert sum(block.start == datetime(2027, 1, 11, 8, 0) for block in blocks) == 3
    assert any(block.start == datetime(2027, 1, 11, 9, 0) for block in blocks)
    assert _peak_concurrency(blocks) == 3
    for block in blocks:
        assert block.end <= block.start.replace(hour=17, minute=0)
        assert not (block.start.time() < datetime(2027, 1, 11, 12, 0).time() < block.end.time() and block.end.hour >= 12)


def test_sls_clean_started_at_1900_can_be_unloaded_at_0800():
    machine = Machine(
        "SLS-X",
        "SLS",
        200,
        250,
        330,
        ("PA12", "TPU"),
        "PA12",
        "Idle",
        "",
    )
    order = _order(qty=1, finish="Raw")
    order = Order(
        order.order_id,
        order.customer,
        order.part_name,
        1,
        "TPU",
        "Raw",
        ("SLS",),
        14,
        14,
        10,
        0.7,
        order.due,
        order.priority,
        "",
    )
    initial = MachineInitial(machine.machine_id, datetime(2027, 1, 11, 19, 0), "")
    finish = earliest_alone_finish(order, machine, initial, build_heights_mm=(10,))
    assert finish.build_starts == (datetime(2027, 1, 12, 8, 0),)


def test_third_mjf_build_waits_until_a_unit_has_cooled():
    machine = Machine("M", "MJF", 380, 284, 380, ("PA12",), "PA12", "Idle", "")
    initial = MachineInitial(
        machine.machine_id,
        datetime(2027, 1, 11, 8, 0),
        "",
        build_units=2,
        off_machine_cool_hours=6,
    )
    finish = earliest_alone_finish(
        _order(qty=3, finish="Raw"),
        machine,
        initial,
        build_heights_mm=(10, 10, 10),
    )
    first_unload = datetime(2027, 1, 11, 10, 12)
    assert finish.build_starts[0] == datetime(2027, 1, 11, 8, 0)
    assert finish.build_starts[2] == first_unload + timedelta(hours=6)
    assert finish.build_starts[2] > finish.build_starts[1] + timedelta(hours=2, minutes=12)


def _peak_concurrency(blocks) -> int:
    events: list[tuple[datetime, int]] = []
    for block in blocks:
        events.append((block.start, 1))
        events.append((block.end, -1))
    events.sort(key=lambda item: (item[0], item[1]))
    current = 0
    peak = 0
    for _, delta in events:
        current += delta
        peak = max(peak, current)
    return peak


def test_painted_parts_and_dye_batches_are_real_blocks():
    painted = _order(qty=12, finish="Sanded + painted")
    labour = estimate_labour(painted, "SLA")
    assert labour.total_minutes - 10 == 888
    assert labour.total_minutes == 12 * (4 + 70) + 10
    assert labour.last_part_chain_minutes == 4 + 70 + 10

    dyed = _order(qty=548, finish="Dyed black")
    dye = estimate_labour(dyed, "SLS")
    assert dye.dye_batches == 3
    assert dye.total_minutes == 548 * 1 + 3 * 60 + 10


def _order(qty: int, finish: str) -> Order:
    return Order(
        order_id="T",
        customer="A",
        part_name="part",
        qty=qty,
        material="PA12",
        finish=finish,
        allowed_technology=("SLA",),
        bbox_x_mm=10,
        bbox_y_mm=10,
        bbox_z_mm=10,
        part_volume_cm3=1,
        due=datetime(2027, 1, 12, 17, 30),
        priority="Normal",
        notes="",
    )
