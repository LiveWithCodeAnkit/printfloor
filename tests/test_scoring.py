"""The objective is one weighted sum, not a lexicographic sort."""

from datetime import datetime

from printfloor.scoring import hours_late, lateness_score, total_score


def test_on_time_scores_zero_and_the_cap_stops_the_hours():
    assert lateness_score("Normal", 0) == 0
    assert lateness_score("Rush", 0.5) == 100 * (1 + 0.5)
    assert lateness_score("Normal", 300) == 1 * (1 + 24)
    assert lateness_score("Rush", 24) == lateness_score("Rush", 120)


def test_without_the_cap_a_long_normal_slip_can_still_outweigh_a_short_rush():
    # Decision 11. The default cap is what stops a 100 h Rush from buying other orders.
    rush = total_score([("Rush", 0.5)], cap=300)
    normal = total_score([("Normal", 300)], cap=300)
    assert normal > rush
    assert total_score([("Normal", 300)]) < total_score([("Rush", 0.5)])


def test_hours_late_uses_the_ready_instant_not_an_earlier_unload():
    due = datetime(2027, 1, 14, 17, 30)
    unload = datetime(2027, 1, 14, 16, 0)
    ready = datetime(2027, 1, 14, 22, 0)
    assert hours_late(unload, due) == 0
    assert hours_late(ready, due) == 4.5
