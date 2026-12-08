"""One operator cannot start or unload two machines at the same minute."""

from datetime import datetime, timedelta

from printfloor.loader import load_floor, load_overrides
from printfloor.operators import OperatorBoard
from printfloor.models import Machine, MachineInitial, Order, Overrides
from printfloor.planner import PlanSettings, _dedicated_ready, _init_cursors, plan
from printfloor.postproc import pack_orders


def _late(settings: PlanSettings) -> int:
    machines, orders = load_floor()
    overrides = load_overrides()
    result = plan(machines, orders, overrides, settings)
    packed = pack_orders(orders, result.builds, settings.dye_pooling)
    return sum(1 for item in packed.outcomes if item.late_hours > 1e-9)


def test_a_zero_minute_visit_does_not_queue():
    board = OperatorBoard(1, 0)
    monday = datetime(2027, 1, 11, 8, 0)
    assert board.reserve(monday) == monday
    assert board.reserve(monday) == monday
    assert board.bookings == []


def test_one_operator_takes_the_next_visit_twenty_minutes_later():
    board = OperatorBoard(1, 20)
    monday = datetime(2027, 1, 11, 8, 0)
    assert board.reserve(monday) == monday
    assert board.reserve(monday) == datetime(2027, 1, 11, 8, 20)
    late = datetime(2027, 1, 11, 19, 50)
    assert board.reserve(late) == datetime(2027, 1, 12, 8, 0)


def test_one_operator_and_twenty_minutes_makes_more_orders_late():
    shared = dict(rush_policy="defer", orientation_policy="best_throughput")
    open_late = _late(PlanSettings(**shared))
    tight_late = _late(PlanSettings(**shared, operators=1, handling_minutes=20))
    assert open_late == 13
    assert tight_late == 15
    machines, orders = load_floor()
    overrides = load_overrides()
    result = plan(machines, orders, overrides, PlanSettings(**shared, operators=1, handling_minutes=20))
    visits: list[tuple[datetime, datetime]] = []
    for build in result.builds:
        assert build.start is not None and build.unload is not None
        visits.append((build.start, build.start + timedelta(minutes=20)))
        visits.append((build.unload, build.unload + timedelta(minutes=20)))
    for index, (start, end) in enumerate(visits):
        others = sum(1 for begin, finish in visits if begin < end and finish > start)
        assert others == 1, (index, start, others)


def test_a_booked_operator_is_not_treated_as_free_and_the_board_is_not_consumed():
    machine = Machine("SLA-T", "SLA", 200, 200, 200, ("Tough",), "Tough", "Idle", "")
    order = Order(
        "P2",
        "C",
        "part",
        1,
        "Tough",
        "Raw",
        ("SLA",),
        20,
        20,
        10,
        1,
        datetime(2027, 1, 15, 17, 30),
        "Normal",
        "",
    )
    monday = datetime(2027, 1, 11, 8, 0)
    overrides = Overrides(False, {}, {"SLA-T": MachineInitial("SLA-T", monday, "")})
    cursor = _init_cursors((machine,), overrides)[0]
    board = OperatorBoard(1, 20)
    board.pin(monday)
    ready = _dedicated_ready(cursor, order, 1, PlanSettings(operators=1, handling_minutes=20), board)
    assert ready is not None
    assert ready >= datetime(2027, 1, 11, 10, 8)
    assert len(board.bookings) == 1
    plain = _dedicated_ready(cursor, order, 1, PlanSettings())
    assert plain == datetime(2027, 1, 11, 9, 48)
