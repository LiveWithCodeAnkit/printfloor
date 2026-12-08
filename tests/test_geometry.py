"""Shelf/grid packing: six orientations, the 2 mm gap, and no overlaps."""

from __future__ import annotations

import pytest

from printfloor.geometry import (
    grid_count,
    orientations,
    placements_inside,
    placements_overlap,
    platform_capacity,
    shelf_pack,
)
from printfloor.models import Machine


def _machine(x: float, y: float, z: float) -> Machine:
    return Machine(
        machine_id="T",
        technology="SLA",
        build_x_mm=x,
        build_y_mm=y,
        build_z_mm=z,
        materials_supported=("Standard Grey",),
        material_loaded="Standard Grey",
        status_at_0800_mon="Idle",
        notes="",
    )


def test_six_permutations_when_axes_differ():
    poses = orientations(420, 310, 250)
    assert len(poses) == 6
    assert sum(1 for pose in poses if pose.as_given) == 2
    heights = {pose.height_mm for pose in poses}
    assert heights == {420, 310, 250}


def test_square_platform_holds_one_120_mm_part():
    assert platform_capacity(120, 120, 145, 145, gap_mm=2) == 1
    assert grid_count(120, 120, 145, 145, gap_mm=2) == 1
    assert shelf_pack(((120, 120), (120, 120)), 145, 145, gap_mm=2) is None
    one = shelf_pack(((120, 120),), 145, 145, gap_mm=2)
    assert one is not None
    assert placements_inside(one, 145, 145)
    assert not placements_overlap(one, gap_mm=2)


def test_shelf_of_small_parts_does_not_overlap_or_leave_the_bed():
    capacity = platform_capacity(40, 40, 145, 145, gap_mm=2)
    assert capacity >= 4
    packed = shelf_pack(((40, 40),) * capacity, 145, 145, gap_mm=2)
    assert packed is not None
    assert len(packed) == capacity
    assert placements_inside(packed, 145, 145)
    assert not placements_overlap(packed, gap_mm=2)


def test_orientation_policies_for_five_of_140_by_90_by_40():
    from printfloor.geometry import choose_platform_pose

    machine = _machine(145, 145, 185)
    lowest = choose_platform_pose(140, 90, 40, 5, machine, "lowest_height")
    fastest = choose_platform_pose(140, 90, 40, 5, machine, "best_throughput")
    assert lowest is not None and fastest is not None
    assert (lowest.builds, lowest.height_mm, lowest.parts_per_build) == (5, 40, 1)
    assert lowest.machine_hours == pytest.approx(21.0)
    assert (fastest.builds, fastest.height_mm, fastest.parts_per_build) == (2, 90, 3)
    assert fastest.machine_hours == pytest.approx(16.4)


def test_one_part_uses_geometric_height_and_two_parts_cannot_exceed_z():
    from printfloor.geometry import bed_build_heights

    tall = Machine("S", "SLS", 340, 340, 600, ("PA12",), "PA12", "Idle", "")
    assert bed_build_heights(180, 120, 280, 1, tall) == (120,)
    assert bed_build_heights(420, 310, 250, 1, tall) == (420,)
    short = Machine("S", "SLS", 200, 200, 80, ("PA12",), "PA12", "Idle", "")
    split = bed_build_heights(150, 150, 50, 2, short)
    assert split == (50, 50)
    assert all(height <= short.build_z_mm for height in split)


def test_packing_density_changes_a_multi_part_height_and_not_a_single_part():
    from printfloor.geometry import bed_build_heights

    machine = Machine("S", "SLS", 200, 200, 200, ("PA12",), "PA12", "Idle", "")
    low = bed_build_heights(100, 100, 20, 4, machine, fraction=0.30)
    high = bed_build_heights(100, 100, 20, 4, machine, fraction=0.40)
    assert low == (67,)
    assert high == (50,)
    assert bed_build_heights(100, 100, 20, 1, machine, fraction=0.30) == (20,)


def test_bed_height_follows_the_parts_in_the_build():
    from printfloor.geometry import bed_build_heights

    machine = Machine(
        "M",
        "MJF",
        380,
        284,
        380,
        ("PA12",),
        "PA12",
        "Idle",
        "",
    )
    heights = bed_build_heights(62, 62, 28, 16, machine)
    assert heights is not None
    assert len(heights) == 1
    assert heights[0] < 80


def test_duct_fits_tall_machine_only_on_end():
    from printfloor.geometry import fitting_orientations, lowest_orientation

    machine = _machine(340, 340, 600)
    fitting = fitting_orientations(420, 310, 250, machine)
    assert fitting
    assert not any(pose.as_given for pose in fitting)
    chosen = lowest_orientation(420, 310, 250, machine)
    assert chosen is not None
    assert chosen.height_mm == 420
    short = _machine(200, 250, 330)
    assert fitting_orientations(420, 310, 250, short) == ()
