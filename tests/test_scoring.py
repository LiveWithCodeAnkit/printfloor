"""The objective is one weighted sum, not a lexicographic sort."""

from datetime import datetime

from printfloor.scoring import hours_late, lateness_score, total_score


def test_on_time_scores_zero_and_weight_scales_penalty_plus_hours():
    assert lateness_score("Normal", 0) == 0
    assert lateness_score("Rush", 0.5) == 100 * (1 + 0.5)
    assert lateness_score("Normal", 300) == 1 * (1 + 300)


def test_a_long_normal_slip_can_outweigh_a_short_rush_slip():
    # Lexicographic late-count would rank any late Rush as worse, whatever the hours.
    rush = total_score([("Rush", 0.5)])
    normal = total_score([("Normal", 300)])
    assert normal > rush


def test_hours_late_uses_the_ready_instant_not_an_earlier_unload():
    due = datetime(2027, 1, 14, 17, 30)
    unload = datetime(2027, 1, 14, 16, 0)
    ready = datetime(2027, 1, 14, 22, 0)
    assert hours_late(unload, due) == 0
    assert hours_late(ready, due) == 4.5
