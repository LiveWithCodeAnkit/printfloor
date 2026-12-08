"""The printed schedule is a row of its own. The sweep winner stays visible beside it."""

import csv

from printfloor.scoring import Scenario, _write


def _scenario(**overrides) -> Scenario:
    fields = dict(
        rush_policy="defer",
        orientation_policy="best_throughput",
        cooldown_basis="full",
        packing_density=0.35,
        dye_pooling="off",
        use_alternatives=False,
        late_cap=24.0,
        weight_profile="default",
        role="eligible",
        ready_score=3525.52,
        packed_score=3791.97,
        late_ready=10,
        late_packed=13,
        print_limited=13,
        labour_limited=0,
        spill_builds=10,
        n_builds=61,
        ready_late_ids=(),
        packed_late_ids=(),
        result_report="",
        outcomes=(),
        builds=(),
    )
    fields.update(overrides)
    return Scenario(**fields)


def test_published_row_matches_the_schedule_after_search_and_keeps_the_sweep(tmp_path):
    sweep = _scenario()
    published = _scenario(late_packed=9, packed_score=2579.45, late_ready=8, print_limited=9, n_builds=60)
    path = tmp_path / "scenarios.csv"
    _write([sweep], path, sweep, sweep, published)
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert rows[0]["chosen"] == "count+score"
    assert rows[0]["role"] == "eligible"
    assert rows[0]["late_packed"] == "13"
    assert rows[0]["packed_score"] == "3791.97"
    printed = [row for row in rows if row["chosen"] == "published"]
    assert len(printed) == 1
    assert printed[0]["role"] == "published"
    assert printed[0]["late_packed"] == "9"
    assert printed[0]["packed_score"] == "2579.45"
    assert int(printed[0]["late_packed"]) == published.late_packed
    assert float(printed[0]["packed_score"]) == published.packed_score
