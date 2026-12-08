"""Domain records. CSV rows stay immutable; schedule objects are filled later."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Machine:
    """One row of machines.csv. Status text is stored verbatim and not interpreted."""

    machine_id: str
    technology: str
    build_x_mm: float
    build_y_mm: float
    build_z_mm: float
    materials_supported: tuple[str, ...]
    material_loaded: str
    status_at_0800_mon: str
    notes: str


@dataclass(frozen=True)
class Order:
    """One row of orders.csv. Quantity is a count, not one record per piece."""

    order_id: str
    customer: str
    part_name: str
    qty: int
    material: str
    finish: str
    allowed_technology: tuple[str, ...]
    bbox_x_mm: float
    bbox_y_mm: float
    bbox_z_mm: float
    part_volume_cm3: float
    due: datetime
    priority: str
    notes: str


@dataclass(frozen=True)
class Part:
    """Geometry of a single piece. The order still owns the quantity."""

    order_id: str
    bbox_x_mm: float
    bbox_y_mm: float
    bbox_z_mm: float
    volume_cm3: float
    material: str
    finish: str


def part_template(order: Order) -> Part:
    """One piece of `order`. A 500-off run stays a quantity, not 500 objects."""

    return Part(
        order_id=order.order_id,
        bbox_x_mm=order.bbox_x_mm,
        bbox_y_mm=order.bbox_y_mm,
        bbox_z_mm=order.bbox_z_mm,
        volume_cm3=order.part_volume_cm3,
        material=order.material,
        finish=order.finish,
    )


@dataclass(frozen=True)
class MaterialAlternative:
    """A substitution a human typed into overrides.json. Not applied unless asked."""

    tech: str
    material: str
    needs_customer_confirmation: bool


@dataclass(frozen=True)
class MachineInitial:
    """Monday-morning availability, transcribed from status prose. Not parsed from it."""

    machine_id: str
    free_at: datetime
    blocked_reason: str
    build_units: int | None = None
    off_machine_cool_hours: float | None = None


@dataclass(frozen=True)
class Overrides:
    """Human decisions. Order and machine ids are allowed in this data, not in rules."""

    use_alternatives: bool
    alternatives: dict[str, tuple[MaterialAlternative, ...]]
    machine_initial: dict[str, MachineInitial]


@dataclass
class Build:
    """A set of pieces that share one machine, one material, and one start.

    Times stay None until the planner schedules the build (M3).
    `contents` is (order_id, quantity) pairs.
    """

    build_id: str
    machine_id: str
    technology: str
    material: str
    contents: tuple[tuple[str, int], ...]
    reason: str
    height_mm: float | None = None
    fill_ratio: float | None = None
    changeover_start: datetime | None = None
    changeover_end: datetime | None = None
    start: datetime | None = None
    print_end: datetime | None = None
    unload: datetime | None = None
    parts_ready: datetime | None = None


@dataclass
class MachineState:
    """Where a machine is during planning. `unit_free_at` is for multi-unit machines."""

    machine_id: str
    free_at: datetime
    loaded_material: str
    unit_free_at: tuple[datetime, ...] = ()


@dataclass(frozen=True)
class PostTask:
    """One contiguous block of technician work. It must not cross lunch or end of shift."""

    technician_id: str
    start: datetime
    end: datetime
    order_id: str
    step: str
    parts: int
    minutes: int


@dataclass(frozen=True)
class Finding:
    """A data-quality or feasibility note. Orders are never dropped because of one."""

    order_id: str
    severity: str
    code: str
    message: str
