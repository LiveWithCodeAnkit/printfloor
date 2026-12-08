"""Removing an order reruns dispatch, reorder, and local search without that order."""

from printfloor.loader import load_floor, load_overrides
from printfloor.planner import PlanSettings
from printfloor.what_if import plan_without
from printfloor.scoring import _local_search


def test_removal_excludes_the_order_from_local_search(monkeypatch):
    seen: list[set[str]] = []
    real = _local_search

    def spy(machines, orders, overrides, scenario, plan, settings_type):
        seen.append({item.order_id for item in scenario.outcomes})
        return real(machines, orders, overrides, scenario, plan, settings_type)

    monkeypatch.setattr("printfloor.what_if._local_search", spy)
    machines, orders = load_floor()
    overrides = load_overrides()
    settings = PlanSettings(rush_policy="defer", orientation_policy="best_throughput")
    found = {}
    for order_id in ("ORD-1031", "ORD-1017"):
        seen.clear()
        result = plan_without(machines, orders, overrides, settings, order_id)
        assert seen, "local search did not run"
        assert all(order_id not in ids for ids in seen)
        assert order_id not in result.late_ids
        found[order_id] = result
    assert found["ORD-1031"].late_packed == 9
    assert abs(found["ORD-1031"].packed_score - 549.00) < 0.02
    assert found["ORD-1017"].late_packed == 7
    assert abs(found["ORD-1017"].packed_score - 3415.40) < 0.02
