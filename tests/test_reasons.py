"""Print-limited reasons name the cool-down that technology actually has."""

from datetime import datetime

from printfloor.models import Machine, Order
from printfloor.report import print_limited_reason, unscheduled_reason


def test_print_limited_reasons_follow_the_technology():
    sla = print_limited_reason({"SLA"})
    dlp = print_limited_reason({"DLP"})
    sls = print_limited_reason({"SLS"})
    mjf = print_limited_reason({"MJF"})
    assert "MJF" not in sla
    assert "MJF" not in dlp
    assert "cool-down is inside the machine" in sls
    assert "MJF" not in sls
    assert "6 hours after unload" in mjf
    assert "SLS" not in mjf


def test_unscheduled_reason_names_material_only_when_no_machine_lists_it():
    wax = Order(
        "ORD-1002",
        "Orchid",
        "ring",
        1,
        "Castable Wax",
        "Raw",
        ("SLA",),
        10,
        10,
        10,
        1,
        datetime(2027, 1, 12, 17, 30),
        "Normal",
        "",
    )
    too_tall = Order(
        "TALL",
        "A",
        "mast",
        1,
        "Tough",
        "Raw",
        ("SLA",),
        10,
        10,
        500,
        1,
        datetime(2027, 1, 12, 17, 30),
        "Normal",
        "",
    )
    machines = (Machine("SLA-1", "SLA", 145, 145, 145, ("Tough",), "Tough", "Idle", ""),)
    assert unscheduled_reason(wax, machines) == "No machine can run this material."
    assert unscheduled_reason(too_tall, machines) == "No allowed machine can hold one part."
    assert "material" not in unscheduled_reason(too_tall, machines)
