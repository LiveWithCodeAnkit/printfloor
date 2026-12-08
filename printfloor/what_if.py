"""Plan the same week with one order left off the floor.

The order id comes from the caller. Nothing in the dispatch treats a named
order as special. Dropping it is the outsourcing question: how many of the
orders that remain are still late, and what the score becomes.

The counterfactual uses the published settings and the same passes as the
printed schedule: one dispatch, the reorder, then the local search. The order
is removed before the dispatch, so it is absent from every pass. The full
policy sweep is not repeated. That is intentional. The question is this
schedule without the order, not a new choice of rush policy or density.
"""

from __future__ import annotations

from dataclasses import dataclass

from printfloor.models import Machine, Order, Overrides
from printfloor.planner import PlanSettings, is_long_exclusive, plan
from printfloor.scoring import Scenario, _evaluate, _local_search, _reorder


@dataclass(frozen=True)
class Removal:
    order_id: str
    late_packed: int
    packed_score: float
    late_ids: tuple[str, ...]


def removal_targets(orders: tuple[Order, ...], machines: tuple[Machine, ...], outcomes) -> tuple[str, ...]:
    """A late Rush order, then a one-part order that occupies its only machine for a day."""

    found: list[str] = []
    by_id = {item.order_id: item for item in outcomes}
    for order in orders:
        item = by_id.get(order.order_id)
        if item is not None and item.priority == "Rush" and item.late_hours > 1e-9:
            found.append(order.order_id)
    settings = PlanSettings()
    for order in orders:
        if order.order_id in found:
            continue
        if is_long_exclusive(order, machines, settings):
            found.append(order.order_id)
    return tuple(found)


def plan_without(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
    settings: PlanSettings,
    order_id: str,
) -> Removal:
    if not any(order.order_id == order_id for order in orders):
        raise ValueError(f"no order {order_id}")
    kept = tuple(order for order in orders if order.order_id != order_id)
    scenario = _evaluate(machines, kept, overrides, settings, plan)
    revised, _before, _after, _note = _reorder(machines, kept, overrides, scenario, plan, PlanSettings)
    revised, _search_note = _local_search(machines, kept, overrides, revised, plan, PlanSettings)
    return Removal(order_id, revised.late_packed, revised.packed_score, revised.packed_late_ids)


def settings_from(published: Scenario) -> PlanSettings:
    return PlanSettings(
        rush_policy=published.rush_policy,
        orientation_policy=published.orientation_policy,
        packing_density=published.packing_density,
        cooldown_basis=published.cooldown_basis,
        use_alternatives=published.use_alternatives,
        dye_pooling=published.dye_pooling,
        operators=published.operators,
        handling_minutes=published.handling_minutes,
    )


def removal_lines(
    machines: tuple[Machine, ...],
    orders: tuple[Order, ...],
    overrides: Overrides,
    published: Scenario,
    outcomes,
) -> list[str]:
    """One paragraph per order the printed plan should offer to a vendor."""

    settings = settings_from(published)
    baseline = set(published.packed_late_ids)
    lines: list[str] = []
    for order_id in removal_targets(orders, machines, outcomes):
        revised = plan_without(machines, orders, overrides, settings, order_id)
        was_late = order_id in baseline
        saved = sorted(baseline - {order_id} - set(revised.late_ids))
        newly = sorted(set(revised.late_ids) - baseline)
        place = "is one of those late orders" if was_late else "is on time on that plan"
        saved_text = ", ".join(saved) if saved else "none"
        newly_text = ", ".join(newly) if newly else "none"
        lines.append(
            f"Remove {order_id} and plan again with the same dispatch, reorder, and local search: {revised.late_packed} late "
            f"among the orders that remain. The printed plan has {published.late_packed} late, and "
            f"this order {place}. Score {revised.packed_score:.2f} versus {published.packed_score:.2f}. "
            f"Orders that were late and finish on time without it: {saved_text}. "
            f"Orders that become late: {newly_text}."
        )
    return lines
