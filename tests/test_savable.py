"""A parts-ready time before the due instant is not savable when the bench cannot pack it."""

from datetime import datetime

from printfloor.models import Machine, MachineInitial, Order, Overrides
from printfloor.planner import PlanSettings, _dedicated_packed, _dedicated_ready, _init_cursors, _savable
from printfloor.timing import packed_by_free_bench


def _floor():
    machine = Machine("SLA-T", "SLA", 200, 200, 200, ("Tough",), "Tough", "Idle", "")
    order = Order(
        "LATE-PACK",
        "A",
        "arm",
        1,
        "Tough",
        "Sanded + painted",
        ("SLA",),
        20,
        20,
        10,
        1,
        datetime(2027, 1, 11, 17, 30),
        "Normal",
        "",
    )
    overrides = Overrides(
        False,
        {},
        {"SLA-T": MachineInitial("SLA-T", datetime(2027, 1, 11, 15, 0), "")},
    )
    cursors = _init_cursors((machine,), overrides)
    return machine, order, cursors


def test_parts_ready_before_the_due_time_is_not_savable_when_packing_misses_it():
    machine, order, cursors = _floor()
    ready_at = datetime(2027, 1, 11, 16, 0)
    packed = packed_by_free_bench(ready_at, ready_at, order, "SLA")
    assert ready_at <= order.due < packed

    settings = PlanSettings()
    ready = _dedicated_ready(cursors[0], order, order.qty, settings)
    finish = _dedicated_packed(cursors[0], order, order.qty, settings)
    assert ready is not None and finish is not None
    assert ready <= order.due
    assert finish > order.due
    assert _savable(order, order.qty, cursors, [order], {order.order_id: order.qty}, (machine,), settings) is False
