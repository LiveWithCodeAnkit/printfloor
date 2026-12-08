"""Findings are generic. Orders are kept. Override ids must exist in the CSVs."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from printfloor.config import PLAN_START
from printfloor.loader import load_floor, load_overrides
from printfloor.main import main
from printfloor.models import Machine, MachineInitial, MaterialAlternative, Order, Overrides
from printfloor.validate import validate


def test_real_floor_flags_match_the_rules_and_keeps_every_order():
    machines, orders = load_floor()
    overrides = load_overrides()
    findings = validate(machines, orders, overrides)
    assert validate(machines, orders, overrides) == findings
    assert len(orders) == 40

    known = {order.order_id for order in orders} | {machine.machine_id for machine in machines}
    assert {item.order_id for item in findings if item.code not in {"OVERLOAD", "CAPACITY"}} <= known
    assert all(item.message and item.code and item.severity for item in findings)
    assert not any(item.code == "UNKNOWN_OVERRIDE_ID" for item in findings)

    past = {order.order_id for order in orders if order.due < PLAN_START}
    assert past == {item.order_id for item in findings if item.code == "PAST_DUE"}
    assert past

    unsupported = {
        order.order_id
        for order in orders
        if not any(
            machine.technology in order.allowed_technology and order.material in machine.materials_supported
            for machine in machines
        )
    }
    assert unsupported == {item.order_id for item in findings if item.code == "NO_MACHINE_MATERIAL"}
    assert any(order.material == "Castable Wax" for order in orders if order.order_id in unsupported)

    groups: dict[tuple, list[str]] = defaultdict(list)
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
        groups[key].append(order.order_id)
    duplicated = {order_id for ids in groups.values() if len(ids) > 1 for order_id in ids}
    assert len(duplicated) >= 2
    assert duplicated == {item.order_id for item in findings if item.code == "POSSIBLE_DUPLICATE"}

    noted = {order.order_id for order in orders if order.notes}
    assert noted == {item.order_id for item in findings if item.code == "NOTE_PRESENT"}

    cannot = {item.order_id for item in findings if item.code == "CANNOT_MEET_DUE"}
    small_pa12 = next(order for order in orders if (order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm, order.qty) == (62, 62, 28, 16))
    rush_sls = next(order for order in orders if (order.bbox_x_mm, order.bbox_y_mm, order.bbox_z_mm) == (180, 120, 280))
    assert small_pa12.order_id not in cannot
    assert rush_sls.order_id in cannot
    assert past.isdisjoint(cannot)
    rush_message = next(item.message for item in findings if item.order_id == rush_sls.order_id and item.code == "CANNOT_MEET_DUE")
    assert "height 120 mm" in rush_message
    assert "28.00 h" in rush_message
    assert {item.severity for item in findings if item.code == "VOLUME_SANITY"} == {"info"}
    labels = {item.order_id for item in findings if item.code in {"OVERLOAD", "CAPACITY"}}
    assert {"SLA", "DLP", "MJF", "SLS", "TECH"} <= labels
    sls = next(item for item in findings if item.order_id == "SLS" and item.code == "OVERLOAD")
    assert "indivisible" in sls.message
    assert "28" in sls.message
    assert "9.5" in sls.message


def test_unknown_override_id_is_an_error():
    machines, orders = load_floor()
    bad = Overrides(
        use_alternatives=False,
        alternatives={"NO-SUCH-ORDER": (MaterialAlternative("SLA", "Clear", True),)},
        machine_initial={},
    )
    findings = validate(machines, orders, bad)
    unknown = [item for item in findings if item.code == "UNKNOWN_OVERRIDE_ID"]
    assert len(unknown) == 1
    assert unknown[0].order_id == "NO-SUCH-ORDER"
    assert "orders.csv" in unknown[0].message


def test_part_that_fits_no_envelope_is_flagged_without_dropping_it():
    machine = Machine(
        "BOX",
        "SLA",
        50,
        50,
        50,
        ("Standard Grey",),
        "Standard Grey",
        "Idle",
        "",
    )
    order = Order(
        "BIG",
        "A",
        "block",
        1,
        "Standard Grey",
        "Raw",
        ("SLA",),
        80,
        80,
        80,
        10,
        datetime(2027, 1, 12, 17, 30),
        "Normal",
        "",
    )
    overrides = Overrides(False, {}, {})
    findings = validate((machine,), (order,), overrides)
    assert any(item.code == "DOES_NOT_FIT" and item.order_id == "BIG" for item in findings)


def test_overload_compares_minimum_hours_with_capacity():
    machine = Machine("SLA-X", "SLA", 145, 145, 185, ("Tough",), "Tough", "Idle", "")
    order = Order(
        "RACK",
        "A",
        "rack",
        5,
        "Tough",
        "Raw",
        ("SLA",),
        140,
        90,
        40,
        10,
        datetime(2027, 1, 11, 12, 0),
        "Normal",
        "",
    )
    overrides = Overrides(
        False,
        {},
        {"SLA-X": MachineInitial("SLA-X", datetime(2027, 1, 11, 8, 0), "")},
    )
    findings = validate((machine,), (order,), overrides)
    overload = [item for item in findings if item.code == "OVERLOAD"]
    assert len(overload) == 1
    assert overload[0].order_id == "SLA"
    assert "indivisible" in overload[0].message
    assert "16.4" in overload[0].message
    assert "machine-hours" in overload[0].message
    labels = {item.order_id for item in findings if item.code in {"OVERLOAD", "CAPACITY"}}
    assert "SLA" in labels
    assert "TECH" in labels


def test_validate_command_prints_the_table(capsys):
    assert main(["validate"]) == 0
    out = capsys.readouterr().out
    assert "PAST_DUE" in out
    assert "NO_MACHINE_MATERIAL" in out
    assert "40 orders kept." in out
