"""The print-time numbers match the README table. Rounding onto the clock is later."""

from __future__ import annotations

import pytest

from printfloor.config import PRINT_RULES, PrintRule


def test_print_rules_match_readme_formulas():
    assert PRINT_RULES["SLA"] == PrintRule(1.0, 0.08, 1.0, "tallest_part")
    assert PRINT_RULES["DLP"] == PrintRule(0.5, 0.02, 1.0, "tallest_part")
    assert PRINT_RULES["SLS"] == PrintRule(2.0, 0.10, 2.0, "packed_bed")
    assert PRINT_RULES["MJF"] == PrintRule(1.5, 0.07, 1.0, "packed_bed")

    sla = PRINT_RULES["SLA"]
    assert sla.base_hours + sla.hours_per_mm * 96 == pytest.approx(8.68)

    dlp = PRINT_RULES["DLP"]
    assert dlp.base_hours + dlp.hours_per_mm * 62 == pytest.approx(1.74)

    sls = PRINT_RULES["SLS"]
    assert sls.base_hours + sls.hours_per_mm * 280 == pytest.approx(30)
    assert (sls.base_hours + sls.hours_per_mm * 280) * sls.occupancy_multiple == pytest.approx(60)

    mjf = PRINT_RULES["MJF"]
    assert mjf.base_hours + mjf.hours_per_mm * 100 == pytest.approx(8.5)


def test_every_technology_is_either_platform_or_bed():
    from printfloor.config import BED_TECHS, PLATFORM_TECHS

    assert set(PRINT_RULES) == PLATFORM_TECHS | BED_TECHS
    assert PLATFORM_TECHS.isdisjoint(BED_TECHS)
