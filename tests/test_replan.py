"""A build that has already started is kept. A down machine scraps the one still on it."""

from datetime import datetime

from printfloor.models import Machine, MachineInitial, Order, Overrides
from printfloor.replan import replan_text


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
