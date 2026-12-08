"""Dispatch keeps every feasible order, explains each build, and compares the SLS conflict."""

from __future__ import annotations

from datetime import datetime, timedelta

from printfloor.loader import load_floor, load_overrides
from printfloor.models import Machine, MachineInitial, Order, Overrides
from printfloor.planner import PlanSettings, plan
from printfloor.timing import snap_to_operator_window


def test_defer_keeps_the_only_machine_and_asap_gives_it_to_the_rush():
    machines, orders = load_floor()
    overrides = load_overrides()
    deferred = plan(machines, orders, overrides, PlanSettings(rush_policy="defer"))
    rushed = plan(machines, orders, overrides, PlanSettings(rush_policy="asap"))

    duct = _first(deferred, "ORD-1017")
    assert duct.machine_id == "SLS-1"
    assert duct.start == datetime(2027, 1, 11, 9, 0)
    assert duct.height_mm == 420
    assert duct.reason

    rush = _first(rushed, "ORD-1031")
    assert rush.machine_id == "SLS-1"
    assert rush.start == datetime(2027, 1, 11, 9, 0)
    assert rush.height_mm == 120
    duct_after = _first(rushed, "ORD-1017")
    assert duct_after.start is not None and rush.unload is not None
    assert duct_after.start >= rush.unload

    assert "Option A" in deferred.report
    assert "Option B" in deferred.report
    assert "Option C" in deferred.report
    assert "ORD-1017" in deferred.report and "ORD-1031" in deferred.report
    assert "SLS-2" in deferred.report
    assert "height 280" in deferred.report
    assert "Lowest weighted sum is option A" in deferred.report
    assert "2065.50" in deferred.report
    assert "5150.00" in deferred.report
    assert "11550.00" in deferred.report
    for build in rushed.builds:
        if build.technology == "MJF":
            assert build.unload is not None and build.parts_ready is not None
            assert build.parts_ready == build.unload + timedelta(hours=6)
    covers = [count for build in deferred.builds for oid, count in build.contents if oid == "ORD-1010"]
    clips = [count for build in deferred.builds for oid, count in build.contents if oid == "ORD-1040"]
    assert covers == [50]
    assert clips and max(clips) > 1 and len(clips) < 7


def test_every_feasible_order_is_placed_once_and_every_build_has_a_reason():
    machines, orders = load_floor()
    overrides = load_overrides()
    again = plan(machines, orders, overrides)
    result = plan(machines, orders, overrides)
    assert [(build.build_id, build.start, build.contents, build.reason) for build in result.builds] == [
        (build.build_id, build.start, build.contents, build.reason) for build in again.builds
    ]
    assert {order_id for order_id, _reason in result.unscheduled} == {"ORD-1002"}
    assert all(build.reason.strip() for build in result.builds)

    placed: dict[str, int] = {}
    for build in result.builds:
        assert build.start is not None and build.unload is not None
        assert snap_to_operator_window(build.start) == build.start
        assert snap_to_operator_window(build.unload) == build.unload
        if build.changeover_start is not None:
            assert snap_to_operator_window(build.changeover_start) == build.changeover_start
        for order_id, count in build.contents:
            placed[order_id] = placed.get(order_id, 0) + count
    expected = {order.order_id: order.qty for order in orders if order.order_id != "ORD-1002"}
    assert placed == expected

    by_machine: dict[str, list] = {}
    for build in result.builds:
        by_machine.setdefault(build.machine_id, []).append(build)
    for machine_builds in by_machine.values():
        ordered = sorted(machine_builds, key=lambda build: build.changeover_start or build.start)
        for earlier, later in zip(ordered, ordered[1:]):
            earlier_end = earlier.unload
            later_start = later.changeover_start or later.start
            assert earlier_end <= later_start


def test_yield_long_waits_and_alt_machine_uses_the_taller_pose():
    machines, orders = load_floor()
    overrides = load_overrides()
    released = plan(machines, orders, overrides, PlanSettings(rush_policy="yield_long"))
    hog = _first(released, "ORD-1017")
    earlier = [
        build
        for build in released.builds
        if build.machine_id == hog.machine_id
        and build.start is not None
        and hog.start is not None
        and build.start < hog.start
        and all(order_id != "ORD-1017" for order_id, _count in build.contents)
    ]
    assert earlier
    assert hog.start > datetime(2027, 1, 11, 9, 0)

    alternate = plan(machines, orders, overrides, PlanSettings(rush_policy="alt_machine"))
    rush = _first(alternate, "ORD-1031")
    assert rush.machine_id == "SLS-2"
    assert rush.height_mm == 280
    assert rush.start == datetime(2027, 1, 11, 8, 0)


def test_packing_density_changes_the_scheduled_height():
    machine = Machine("SLS-X", "SLS", 200, 200, 200, ("PA12",), "PA12", "Idle", "")
    order = Order(
        "BLOCK",
        "A",
        "block",
        4,
        "PA12",
        "Raw",
        ("SLS",),
        100,
        100,
        20,
        10,
        datetime(2027, 1, 15, 17, 30),
        "Normal",
        "",
    )
    overrides = Overrides(
        False,
        {},
        {"SLS-X": MachineInitial("SLS-X", datetime(2027, 1, 11, 8, 0), "")},
    )
    low = plan((machine,), (order,), overrides, PlanSettings(packing_density=0.30))
    high = plan((machine,), (order,), overrides, PlanSettings(packing_density=0.40))
    assert low.builds[0].height_mm == 67
    assert high.builds[0].height_mm == 50
    assert "height" in low.builds[0].reason


def _first(result, order_id: str):
    found = [build for build in result.builds if any(oid == order_id for oid, _count in build.contents)]
    assert found, order_id
    return min(found, key=lambda build: build.start)
