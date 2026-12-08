"""A build that has already started is kept. A down machine scraps the one still on it."""

from datetime import datetime

from printfloor.models import Build, Machine, MachineInitial, Order, Overrides
from printfloor.postproc import pack_orders
from printfloor.replan import pack_frozen_and_new, replan_text


def test_a_started_build_is_frozen_and_a_down_machine_scraps_the_one_still_printing():
    machine = Machine("SLS-X", "SLS", 200, 200, 200, ("PA12",), "PA12", "Idle", "")
    order = Order(
        "BLOCK",
        "A",
        "block",
        1,
        "PA12",
        "Raw",
        ("SLS",),
        20,
        20,
        20,
        1,
        datetime(2027, 1, 15, 17, 30),
        "Normal",
        "",
    )
    overrides = Overrides(False, {}, {"SLS-X": MachineInitial("SLS-X", datetime(2027, 1, 11, 8, 0), "")})
    schedule = {
        "settings": {
            "rush_policy": "defer",
            "orientation_policy": "lowest_height",
            "packing_density": 0.35,
            "cooldown_basis": "full",
            "use_alternatives": False,
            "dye_pooling": "off",
        },
        "builds": [
            {
                "build_id": "B001",
                "machine_id": "SLS-X",
                "technology": "SLS",
                "material": "PA12",
                "contents": [["BLOCK", 1]],
                "reason": "already started",
                "height_mm": 20,
                "changeover_start": None,
                "changeover_end": None,
                "start": "2027-01-11T08:00",
                "print_end": "2027-01-11T12:00",
                "unload": "2027-01-11T16:00",
                "parts_ready": "2027-01-11T16:00",
            }
        ],
        "orders": [
            {
                "order_id": "BLOCK",
                "priority": "Normal",
                "due": "2027-01-15T17:30",
                "packed_at": "2027-01-11T16:10",
                "late_hours": 0,
                "kind": "on_time",
            }
        ],
    }
    kept = replan_text(
        (machine,),
        (order,),
        overrides,
        schedule,
        datetime(2027, 1, 11, 10, 0),
        [],
    )
    assert "Frozen" in kept
    assert "B001" in kept
    scrapped = replan_text(
        (machine,),
        (order,),
        overrides,
        schedule,
        datetime(2027, 1, 11, 10, 0),
        ["machine_down:SLS-X:2027-01-11T09:00/2027-01-11T18:00"],
    )
    assert "Scrapped" in scrapped
    assert "returned to the pool" in scrapped
    planned = scrapped.split("Builds planned from", 1)[1].split("Newly late", 1)[0]
    new_ids = [line.split()[1] for line in planned.splitlines() if line.startswith("- ")]
    assert new_ids
    assert "B001" not in new_ids
    assert all(item.startswith("R-B") for item in new_ids)


def test_a_new_build_does_not_reuse_a_frozen_id():
    machine = Machine("SLS-X", "SLS", 200, 200, 200, ("PA12",), "PA12", "Idle", "")
    started = Order(
        "BLOCK",
        "A",
        "block",
        1,
        "PA12",
        "Raw",
        ("SLS",),
        20,
        20,
        20,
        1,
        datetime(2027, 1, 15, 17, 30),
        "Normal",
        "",
    )
    waiting = Order(
        "TAIL",
        "A",
        "tail",
        1,
        "PA12",
        "Raw",
        ("SLS",),
        20,
        20,
        20,
        1,
        datetime(2027, 1, 15, 17, 30),
        "Normal",
        "",
    )
    overrides = Overrides(False, {}, {"SLS-X": MachineInitial("SLS-X", datetime(2027, 1, 11, 8, 0), "")})
    schedule = {
        "settings": {
            "rush_policy": "defer",
            "orientation_policy": "lowest_height",
            "packing_density": 0.35,
            "cooldown_basis": "full",
            "use_alternatives": False,
            "dye_pooling": "off",
        },
        "builds": [
            {
                "build_id": "B001",
                "machine_id": "SLS-X",
                "technology": "SLS",
                "material": "PA12",
                "contents": [["BLOCK", 1]],
                "reason": "already started",
                "height_mm": 20,
                "changeover_start": None,
                "changeover_end": None,
                "start": "2027-01-11T08:00",
                "print_end": "2027-01-11T12:00",
                "unload": "2027-01-11T16:00",
                "parts_ready": "2027-01-11T16:00",
            }
        ],
        "orders": [],
    }
    text = replan_text(
        (machine,),
        (started, waiting),
        overrides,
        schedule,
        datetime(2027, 1, 11, 10, 0),
        [],
    )
    frozen = text.split("Frozen", 1)[1].split("Scrapped", 1)[0]
    planned = text.split("Builds planned from", 1)[1].split("Newly late", 1)[0]
    new_ids = [line.split()[1] for line in planned.splitlines() if line.startswith("- ")]
    assert "B001" in frozen
    assert new_ids
    assert "B001" not in new_ids
    assert all(item.startswith("R-B") for item in new_ids)


def test_ord_1038_counts_six_frozen_parts_and_four_new_parts():
    order = Order(
        "ORD-1038",
        "Vayu Drones",
        "arm",
        10,
        "Tough",
        "Raw",
        ("SLA",),
        95,
        20,
        15,
        6.5,
        datetime(2027, 1, 12, 17, 30),
        "Normal",
        "",
    )
    frozen = Build(
        "B013",
        "SLA-2",
        "SLA",
        "Tough",
        (("ORD-1038", 6),),
        "already started",
        parts_ready=datetime(2027, 1, 12, 16, 50),
        start=datetime(2027, 1, 12, 8, 0),
        unload=datetime(2027, 1, 12, 16, 50),
    )
    fresh = Build(
        "R-B002",
        "SLA-1",
        "SLA",
        "Tough",
        (("ORD-1038", 4),),
        "planned from now",
        parts_ready=datetime(2027, 1, 12, 9, 0),
        start=datetime(2027, 1, 12, 9, 0),
        unload=datetime(2027, 1, 12, 9, 0),
    )
    only_new = pack_orders((order,), (fresh,), "off")
    both = pack_frozen_and_new((order,), [frozen], [fresh])
    new_item = next(item for item in only_new.outcomes if item.order_id == "ORD-1038")
    full_item = next(item for item in both.outcomes if item.order_id == "ORD-1038")
    assert sum(count for _oid, count in frozen.contents) + sum(count for _oid, count in fresh.contents) == order.qty
    assert new_item.late_hours == 0
    assert full_item.packed_at is not None and new_item.packed_at is not None
    assert full_item.packed_at > new_item.packed_at
    assert full_item.late_hours > 0


def _down_floor():
    down = Machine("SLA-T", "SLA", 200, 200, 200, ("Tough",), "Tough", "Idle", "")
    other = Machine("SLA-U", "SLA", 200, 200, 200, ("Grey",), "Grey", "Idle", "")
    job = Order(
        "JOB",
        "C",
        "block",
        1,
        "Tough",
        "Raw",
        ("SLA",),
        40,
        40,
        50,
        1,
        datetime(2027, 1, 20, 17, 30),
        "Normal",
        "",
    )
    side = Order(
        "SIDE",
        "C",
        "tab",
        1,
        "Grey",
        "Raw",
        ("SLA",),
        20,
        20,
        10,
        1,
        datetime(2027, 1, 20, 17, 30),
        "Normal",
        "",
    )
    overrides = Overrides(
        False,
        {},
        {
            "SLA-T": MachineInitial("SLA-T", datetime(2027, 1, 11, 8, 0), ""),
            "SLA-U": MachineInitial("SLA-U", datetime(2027, 1, 11, 8, 0), ""),
        },
    )
    schedule = {
        "settings": {
            "rush_policy": "asap",
            "orientation_policy": "lowest_height",
            "packing_density": 0.35,
            "cooldown_basis": "full",
            "use_alternatives": False,
            "dye_pooling": "off",
        },
        "builds": [],
        "orders": [],
    }
    return (down, other), (job, side), overrides, schedule


def _planned_start(text: str, machine_id: str) -> str:
    for line in text.splitlines():
        if line.startswith("- R-") and machine_id in line:
            return line
    raise AssertionError(machine_id)


def test_a_future_down_window_stays_empty_and_the_machine_starts_after_it():
    machines, orders, overrides, schedule = _down_floor()
    text = replan_text(
        machines,
        orders,
        overrides,
        schedule,
        datetime(2027, 1, 13, 7, 0),
        ["machine_down:SLA-T:2027-01-13T10:00/2027-01-13T14:00"],
    )
    assert "start 2027-01-13 14:00" in _planned_start(text, "SLA-T")
    assert "start 2027-01-13 08:00" in _planned_start(text, "SLA-U")


def test_two_down_windows_on_one_machine_are_both_kept_clear():
    machines, orders, overrides, schedule = _down_floor()
    text = replan_text(
        (machines[0],),
        (orders[0],),
        overrides,
        schedule,
        datetime(2027, 1, 13, 7, 0),
        [
            "machine_down:SLA-T:2027-01-13T10:00/2027-01-13T12:00",
            "machine_down:SLA-T:2027-01-13T15:00/2027-01-13T16:00",
        ],
    )
    assert "start 2027-01-13 16:00" in _planned_start(text, "SLA-T")


def test_a_down_window_that_contains_now_still_holds_the_machine_until_it_ends():
    machines, orders, overrides, schedule = _down_floor()
    text = replan_text(
        (machines[0],),
        (orders[0],),
        overrides,
        schedule,
        datetime(2027, 1, 13, 11, 0),
        ["machine_down:SLA-T:2027-01-13T10:00/2027-01-13T14:00"],
    )
    assert "start 2027-01-13 14:00" in _planned_start(text, "SLA-T")
