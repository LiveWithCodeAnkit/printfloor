"""Orientation, fit, and shelf/grid packing.

SLA/DLP parts sit on the platform. The build uses the lowest-height orientation
whose footprint fits, then a shelf of those footprints with a gap (README
lines 26–27, decision 4). In-plane 90° rotation is allowed. SLS/MJF use the
six orientations for fit; bed height is applied by the caller.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

from printfloor.config import BED_PACK_FRACTION, PART_GAP_MM, PRINT_RULES
from printfloor.models import Machine


@dataclass(frozen=True)
class Orientation:
    """One assignment of the bounding box to the machine axes.

    `as_given` is true when the stated Z axis is the height. A 90° turn in
    the plane keeps that flag; it does not count as rotating onto another face.
    """

    footprint_x_mm: float
    footprint_y_mm: float
    height_mm: float
    as_given: bool


@dataclass(frozen=True)
class Placement:
    """Axis-aligned footprint on a platform, millimetres from the platform origin."""

    x_mm: float
    y_mm: float
    w_mm: float
    d_mm: float


def orientations(x_mm: float, y_mm: float, z_mm: float) -> tuple[Orientation, ...]:
    """The six axis permutations. Stated height is axis index 2."""

    dims = (x_mm, y_mm, z_mm)
    found: list[Orientation] = []
    seen: set[tuple[float, float, float, bool]] = set()
    for perm in itertools.permutations((0, 1, 2)):
        footprint_x = dims[perm[0]]
        footprint_y = dims[perm[1]]
        height = dims[perm[2]]
        as_given = perm[2] == 2
        key = (footprint_x, footprint_y, height, as_given)
        if key in seen:
            continue
        seen.add(key)
        found.append(Orientation(footprint_x, footprint_y, height, as_given))
    return tuple(found)


def footprint_fits(width_mm: float, depth_mm: float, bed_x_mm: float, bed_y_mm: float) -> bool:
    """True if the rectangle fits on the bed, including a 90° in-plane turn."""

    straight = width_mm <= bed_x_mm and depth_mm <= bed_y_mm
    turned = depth_mm <= bed_x_mm and width_mm <= bed_y_mm
    return straight or turned


def orientation_fits(orientation: Orientation, machine: Machine) -> bool:
    """True if this face-down pose fits inside the machine envelope."""

    if orientation.height_mm > machine.build_z_mm:
        return False
    return footprint_fits(
        orientation.footprint_x_mm,
        orientation.footprint_y_mm,
        machine.build_x_mm,
        machine.build_y_mm,
    )


def fitting_orientations(x_mm: float, y_mm: float, z_mm: float, machine: Machine) -> tuple[Orientation, ...]:
    return tuple(item for item in orientations(x_mm, y_mm, z_mm) if orientation_fits(item, machine))


def lowest_orientation(x_mm: float, y_mm: float, z_mm: float, machine: Machine) -> Orientation | None:
    """Lowest height that fits. Ties break toward the smaller footprint."""

    choices = fitting_orientations(x_mm, y_mm, z_mm, machine)
    if not choices:
        return None
    return min(choices, key=lambda item: (item.height_mm, item.footprint_x_mm * item.footprint_y_mm))


def grid_count(
    width_mm: float,
    depth_mm: float,
    bed_x_mm: float,
    bed_y_mm: float,
    gap_mm: float = PART_GAP_MM,
) -> int:
    """How many equal rectangles fit in a regular grid, trying both in-plane rotations."""

    return max(
        _grid_along(width_mm, depth_mm, bed_x_mm, bed_y_mm, gap_mm),
        _grid_along(depth_mm, width_mm, bed_x_mm, bed_y_mm, gap_mm),
    )


def _grid_along(
    width_mm: float,
    depth_mm: float,
    bed_x_mm: float,
    bed_y_mm: float,
    gap_mm: float,
) -> int:
    if width_mm <= 0 or depth_mm <= 0 or width_mm > bed_x_mm or depth_mm > bed_y_mm:
        return 0
    along_x = math.floor((bed_x_mm + gap_mm) / (width_mm + gap_mm))
    along_y = math.floor((bed_y_mm + gap_mm) / (depth_mm + gap_mm))
    return along_x * along_y


def shelf_pack(
    footprints_mm: tuple[tuple[float, float], ...] | list[tuple[float, float]],
    bed_x_mm: float,
    bed_y_mm: float,
    gap_mm: float = PART_GAP_MM,
) -> tuple[Placement, ...] | None:
    """Pack footprints on a shelf. Each piece may rotate 90° in the plane.

    Returns None when a piece does not fit. Pieces on a shelf share that
    shelf's depth. The next shelf starts `gap_mm` above the previous one.
    """

    items = sorted(footprints_mm, key=lambda item: max(item), reverse=True)
    placements: list[Placement] = []
    y_mm = 0.0
    index = 0
    while index < len(items):
        x_mm = 0.0
        shelf_depth: float | None = None
        placed_here = 0
        while index < len(items):
            width_mm, depth_mm = items[index]
            lead_mm = gap_mm if x_mm > 0 else 0.0
            chosen = _fit_on_shelf(
                width_mm,
                depth_mm,
                bed_x_mm - x_mm,
                bed_y_mm - y_mm,
                shelf_depth,
                lead_mm,
            )
            if chosen is None:
                break
            part_w, part_d = chosen
            x_mm += lead_mm
            placements.append(Placement(x_mm, y_mm, part_w, part_d))
            x_mm += part_w
            if shelf_depth is None:
                shelf_depth = part_d
            placed_here += 1
            index += 1
        if placed_here == 0 or shelf_depth is None:
            return None
        y_mm += shelf_depth
        if index < len(items):
            y_mm += gap_mm
            if y_mm >= bed_y_mm:
                return None
    return tuple(placements)


def _fit_on_shelf(
    width_mm: float,
    depth_mm: float,
    available_x_mm: float,
    available_y_mm: float,
    shelf_depth_mm: float | None,
    lead_mm: float,
) -> tuple[float, float] | None:
    usable_x = available_x_mm - lead_mm
    candidates: list[tuple[float, float]] = []
    for part_w, part_d in ((width_mm, depth_mm), (depth_mm, width_mm)):
        if part_w > usable_x + 1e-6:
            continue
        depth_limit = available_y_mm if shelf_depth_mm is None else shelf_depth_mm
        if part_d <= depth_limit + 1e-6:
            candidates.append((part_w, part_d))
    if not candidates:
        return None
    if shelf_depth_mm is None:
        return min(candidates, key=lambda item: (item[1], -item[0]))
    return max(candidates, key=lambda item: item[0])


def placements_overlap(placements: tuple[Placement, ...] | list[Placement], gap_mm: float) -> bool:
    """True when two footprints are closer than `gap_mm` on both axes."""

    for left_index, left in enumerate(placements):
        for right in placements[left_index + 1 :]:
            separated_x = (
                left.x_mm + left.w_mm + gap_mm <= right.x_mm + 1e-6
                or right.x_mm + right.w_mm + gap_mm <= left.x_mm + 1e-6
            )
            separated_y = (
                left.y_mm + left.d_mm + gap_mm <= right.y_mm + 1e-6
                or right.y_mm + right.d_mm + gap_mm <= left.y_mm + 1e-6
            )
            if not separated_x and not separated_y:
                return True
    return False


def placements_inside(
    placements: tuple[Placement, ...] | list[Placement],
    bed_x_mm: float,
    bed_y_mm: float,
) -> bool:
    return all(
        item.x_mm >= -1e-6
        and item.y_mm >= -1e-6
        and item.x_mm + item.w_mm <= bed_x_mm + 1e-6
        and item.y_mm + item.d_mm <= bed_y_mm + 1e-6
        for item in placements
    )


def platform_capacity(
    width_mm: float,
    depth_mm: float,
    bed_x_mm: float,
    bed_y_mm: float,
    gap_mm: float = PART_GAP_MM,
) -> int:
    """How many copies of one footprint fit. Shelf confirms the grid count."""

    upper = grid_count(width_mm, depth_mm, bed_x_mm, bed_y_mm, gap_mm)
    for count in range(upper, 0, -1):
        packed = shelf_pack(((width_mm, depth_mm),) * count, bed_x_mm, bed_y_mm, gap_mm)
        if packed is not None:
            return count
    return 0


@dataclass(frozen=True)
class PlatformChoice:
    """The face-down pose used for one SLA/DLP order on one machine."""

    height_mm: float
    parts_per_build: int
    builds: int
    machine_hours: float


def choose_platform_pose(
    bbox_x_mm: float,
    bbox_y_mm: float,
    bbox_z_mm: float,
    quantity: int,
    machine: Machine,
    policy: str,
) -> PlatformChoice | None:
    """Choose one of the distinct face-down poses (at most three).

    `lowest_height` is the shortest pose that fits.
    `best_throughput` keeps the pose whose builds take the fewest machine-hours.
    In-plane rotation is already inside the shelf count, so it is not a separate pose.
    """

    if policy not in {"lowest_height", "best_throughput"}:
        raise ValueError(f"unknown orientation policy {policy!r}")
    if quantity < 1 or machine.technology not in PRINT_RULES:
        return None
    rule = PRINT_RULES[machine.technology]
    best_capacity_at_height: dict[float, int] = {}
    for orient in fitting_orientations(bbox_x_mm, bbox_y_mm, bbox_z_mm, machine):
        capacity = platform_capacity(
            orient.footprint_x_mm,
            orient.footprint_y_mm,
            machine.build_x_mm,
            machine.build_y_mm,
        )
        if capacity < 1:
            continue
        if capacity > best_capacity_at_height.get(orient.height_mm, 0):
            best_capacity_at_height[orient.height_mm] = capacity
    if not best_capacity_at_height:
        return None
    choices: list[PlatformChoice] = []
    for height_mm, capacity in best_capacity_at_height.items():
        builds = math.ceil(quantity / capacity)
        one_build = (rule.base_hours + rule.hours_per_mm * height_mm) * rule.occupancy_multiple
        choices.append(PlatformChoice(height_mm, capacity, builds, builds * one_build))
    if policy == "lowest_height":
        return min(choices, key=lambda item: (item.height_mm, item.machine_hours, item.builds))
    return min(choices, key=lambda item: (item.machine_hours, item.builds, item.height_mm))


def bed_build_heights(
    bbox_x_mm: float,
    bbox_y_mm: float,
    bbox_z_mm: float,
    quantity: int,
    machine: Machine,
    fraction: float = BED_PACK_FRACTION,
) -> tuple[float, ...] | None:
    """One height per powder build. Height uses the parts actually in that build.

    A build of one part uses the geometric height of the chosen face, even when
    the bounding box is more than `fraction` of the envelope. The height lift
    applies only when that build holds two or more parts, and then only if the
    lifted height is still within Z. `fraction` defaults to 35%.
    """

    chosen = lowest_orientation(bbox_x_mm, bbox_y_mm, bbox_z_mm, machine)
    if chosen is None or quantity < 1:
        return None
    bbox_mm3 = bbox_x_mm * bbox_y_mm * bbox_z_mm
    xy_mm2 = machine.build_x_mm * machine.build_y_mm
    if bbox_mm3 <= 0 or xy_mm2 <= 0:
        return None
    per_build = _bed_capacity(chosen.height_mm, bbox_mm3, xy_mm2, machine, fraction)
    if per_build < 1:
        return None
    heights: list[float] = []
    remaining = quantity
    while remaining > 0:
        count = min(remaining, per_build)
        if count == 1:
            height_mm = chosen.height_mm
        else:
            height_mm = _bed_height_mm(chosen.height_mm, count, bbox_mm3, xy_mm2, fraction)
        heights.append(height_mm)
        remaining -= count
    return tuple(heights)


def bed_chunk_size(
    bbox_x_mm: float,
    bbox_y_mm: float,
    bbox_z_mm: float,
    quantity: int,
    machine: Machine,
    fraction: float = BED_PACK_FRACTION,
) -> tuple[int, float] | None:
    """How many pieces go in the next powder build, and that build's height."""

    heights = bed_build_heights(bbox_x_mm, bbox_y_mm, bbox_z_mm, quantity, machine, fraction)
    if not heights:
        return None
    chosen = lowest_orientation(bbox_x_mm, bbox_y_mm, bbox_z_mm, machine)
    if chosen is None:
        return None
    bbox_mm3 = bbox_x_mm * bbox_y_mm * bbox_z_mm
    xy_mm2 = machine.build_x_mm * machine.build_y_mm
    per_build = _bed_capacity(chosen.height_mm, bbox_mm3, xy_mm2, machine, fraction)
    count = min(quantity, per_build)
    return count, heights[0]


def _bed_capacity(
    part_height_mm: float,
    bbox_mm3: float,
    xy_mm2: float,
    machine: Machine,
    fraction: float = BED_PACK_FRACTION,
) -> int:
    usable_mm3 = fraction * xy_mm2 * machine.build_z_mm
    per_build = math.floor((usable_mm3 + 1e-6) / bbox_mm3)
    if per_build < 1:
        return 1
    height_mm = _bed_height_mm(part_height_mm, per_build, bbox_mm3, xy_mm2, fraction)
    while per_build > 1 and height_mm > machine.build_z_mm + 1e-6:
        per_build -= 1
        height_mm = _bed_height_mm(part_height_mm, per_build, bbox_mm3, xy_mm2, fraction)
    if height_mm > machine.build_z_mm + 1e-6:
        return 1
    return per_build


def single_part_exceeds_density(
    bbox_x_mm: float,
    bbox_y_mm: float,
    bbox_z_mm: float,
    machine: Machine,
    fraction: float = BED_PACK_FRACTION,
) -> bool:
    """True when one bounding box is above `fraction` of the envelope."""

    envelope = machine.build_x_mm * machine.build_y_mm * machine.build_z_mm
    if envelope <= 0:
        return False
    return (bbox_x_mm * bbox_y_mm * bbox_z_mm) > fraction * envelope


def _bed_height_mm(
    part_height_mm: float,
    count: int,
    bbox_mm3: float,
    xy_mm2: float,
    fraction: float = BED_PACK_FRACTION,
) -> float:
    stacked = (count * bbox_mm3) / (fraction * xy_mm2)
    return max(part_height_mm, float(math.ceil(stacked - 1e-9)))
