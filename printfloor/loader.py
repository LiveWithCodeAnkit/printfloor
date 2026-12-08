"""Load machines.csv, orders.csv, and overrides.json into models.

List fields: materials split on ';', technologies split on '|' (AGENT_PLAN §1).
Whitespace is trimmed. Notes and the Monday status sentence are kept as text.
They are not parsed. A fully blank line is ignored. Any other bad row raises
and is never dropped.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path

from printfloor.models import (
    Machine,
    MachineInitial,
    MaterialAlternative,
    Order,
    Overrides,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
OVERRIDES_PATH = Path(__file__).resolve().parent / "overrides.json"

MACHINE_COLUMNS = (
    "machine_id",
    "technology",
    "build_x_mm",
    "build_y_mm",
    "build_z_mm",
    "materials_supported",
    "material_loaded",
    "status_at_0800_mon",
    "notes",
)

ORDER_COLUMNS = (
    "order_id",
    "customer",
    "part_name",
    "qty",
    "material",
    "finish",
    "allowed_technology",
    "bbox_x_mm",
    "bbox_y_mm",
    "bbox_z_mm",
    "part_volume_cm3",
    "due_date",
    "due_time",
    "priority",
    "notes",
)


def load_floor(
    data_dir: Path | None = None,
) -> tuple[tuple[Machine, ...], tuple[Order, ...]]:
    """Load both CSVs from `data_dir` (default: printfloor/data)."""

    directory = data_dir or DATA_DIR
    machines = load_machines(directory / "machines.csv")
    orders = load_orders(directory / "orders.csv")
    return machines, orders


def load_machines(path: Path) -> tuple[Machine, ...]:
    """Parse machines.csv. Materials are a ';'-separated list."""

    rows = _read_rows(path, MACHINE_COLUMNS)
    machines: list[Machine] = []
    seen: set[str] = set()
    for line_no, row in rows:
        machine_id = _require_text(row, "machine_id", path, line_no)
        if machine_id in seen:
            raise ValueError(f"{path}:{line_no}: duplicate machine_id {machine_id}")
        seen.add(machine_id)
        machines.append(
            Machine(
                machine_id=machine_id,
                technology=_require_text(row, "technology", path, line_no),
                build_x_mm=_require_float(row, "build_x_mm", path, line_no),
                build_y_mm=_require_float(row, "build_y_mm", path, line_no),
                build_z_mm=_require_float(row, "build_z_mm", path, line_no),
                materials_supported=_split_tokens(
                    row.get("materials_supported", ""),
                    ";",
                    path=path,
                    line_no=line_no,
                    column="materials_supported",
                ),
                material_loaded=_require_text(row, "material_loaded", path, line_no),
                status_at_0800_mon=_require_text(row, "status_at_0800_mon", path, line_no),
                notes=(row.get("notes") or "").strip(),
            )
        )
    if not machines:
        raise ValueError(f"{path}: no machine rows")
    return tuple(machines)


def load_orders(path: Path) -> tuple[Order, ...]:
    """Parse orders.csv. Due date and due time become one naive datetime."""

    rows = _read_rows(path, ORDER_COLUMNS)
    orders: list[Order] = []
    seen: set[str] = set()
    for line_no, row in rows:
        order_id = _require_text(row, "order_id", path, line_no)
        if order_id in seen:
            raise ValueError(f"{path}:{line_no}: duplicate order_id {order_id}")
        seen.add(order_id)
        qty = _require_int(row, "qty", path, line_no)
        if qty < 1:
            raise ValueError(f"{path}:{line_no}: qty must be >= 1 (got {qty})")
        orders.append(
            Order(
                order_id=order_id,
                customer=_require_text(row, "customer", path, line_no),
                part_name=_require_text(row, "part_name", path, line_no),
                qty=qty,
                material=_require_text(row, "material", path, line_no),
                finish=_require_text(row, "finish", path, line_no),
                allowed_technology=_split_tokens(
                    row.get("allowed_technology", ""),
                    "|",
                    path=path,
                    line_no=line_no,
                    column="allowed_technology",
                ),
                bbox_x_mm=_require_float(row, "bbox_x_mm", path, line_no),
                bbox_y_mm=_require_float(row, "bbox_y_mm", path, line_no),
                bbox_z_mm=_require_float(row, "bbox_z_mm", path, line_no),
                part_volume_cm3=_require_float(row, "part_volume_cm3", path, line_no),
                due=_require_due(row, path, line_no),
                priority=_require_text(row, "priority", path, line_no),
                notes=(row.get("notes") or "").strip(),
            )
        )
    if not orders:
        raise ValueError(f"{path}: no order rows")
    return tuple(orders)


def load_overrides(path: Path | None = None) -> Overrides:
    """Load explicit human decisions. Does not apply them to orders."""

    path = path or OVERRIDES_PATH
    with path.open(encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: root must be a JSON object")
    unknown = set(raw) - {"use_alternatives", "alternatives", "machine_initial"}
    if unknown:
        raise ValueError(f"{path}: unknown keys: {', '.join(sorted(unknown))}")
    if not isinstance(raw.get("use_alternatives"), bool):
        raise ValueError(f"{path}: use_alternatives must be true or false")

    alternatives: dict[str, tuple[MaterialAlternative, ...]] = {}
    alt_raw = raw.get("alternatives", {})
    if not isinstance(alt_raw, dict):
        raise ValueError(f"{path}: alternatives must be an object")
    for order_id, entries in alt_raw.items():
        if not isinstance(entries, list) or not entries:
            raise ValueError(f"{path}: alternatives.{order_id} must be a non-empty list")
        parsed: list[MaterialAlternative] = []
        for index, entry in enumerate(entries):
            parsed.append(_parse_alternative(entry, path, order_id, index))
        alternatives[str(order_id)] = tuple(parsed)

    initial: dict[str, MachineInitial] = {}
    init_raw = raw.get("machine_initial", {})
    if not isinstance(init_raw, dict):
        raise ValueError(f"{path}: machine_initial must be an object")
    for machine_id, entry in init_raw.items():
        initial[str(machine_id)] = _parse_machine_initial(entry, path, str(machine_id))

    return Overrides(
        use_alternatives=raw["use_alternatives"],
        alternatives=alternatives,
        machine_initial=initial,
    )


def _parse_alternative(
    entry: object,
    path: Path,
    order_id: str,
    index: int,
) -> MaterialAlternative:
    where = f"{path}: alternatives.{order_id}[{index}]"
    if not isinstance(entry, dict):
        raise ValueError(f"{where} must be an object")
    unknown = set(entry) - {"tech", "material", "needs_customer_confirmation"}
    if unknown:
        raise ValueError(f"{where}: unknown keys: {', '.join(sorted(unknown))}")
    tech = entry.get("tech")
    material = entry.get("material")
    confirm = entry.get("needs_customer_confirmation")
    if not isinstance(tech, str) or not tech.strip():
        raise ValueError(f"{where}: tech must be a non-empty string")
    if not isinstance(material, str) or not material.strip():
        raise ValueError(f"{where}: material must be a non-empty string")
    if not isinstance(confirm, bool):
        raise ValueError(f"{where}: needs_customer_confirmation must be true or false")
    return MaterialAlternative(tech.strip(), material.strip(), confirm)


def _parse_machine_initial(entry: object, path: Path, machine_id: str) -> MachineInitial:
    where = f"{path}: machine_initial.{machine_id}"
    if not isinstance(entry, dict):
        raise ValueError(f"{where} must be an object")
    allowed = {"free_at", "blocked_reason", "build_units", "off_machine_cool_hours"}
    unknown = set(entry) - allowed
    if unknown:
        raise ValueError(f"{where}: unknown keys: {', '.join(sorted(unknown))}")
    free_at_raw = entry.get("free_at")
    if not isinstance(free_at_raw, str):
        raise ValueError(f"{where}: free_at must be an ISO datetime string")
    try:
        free_at = datetime.fromisoformat(free_at_raw)
    except ValueError as exc:
        raise ValueError(f"{where}: free_at is not an ISO datetime") from exc
    if free_at.tzinfo is not None:
        raise ValueError(f"{where}: free_at must be naive (floor-local time)")
    reason = entry.get("blocked_reason", "")
    if not isinstance(reason, str):
        raise ValueError(f"{where}: blocked_reason must be a string")
    units = entry.get("build_units")
    if units is not None and (not isinstance(units, int) or isinstance(units, bool) or units < 1):
        raise ValueError(f"{where}: build_units must be an integer >= 1")
    cool = entry.get("off_machine_cool_hours")
    if cool is not None and (isinstance(cool, bool) or not isinstance(cool, (int, float)) or cool < 0):
        raise ValueError(f"{where}: off_machine_cool_hours must be a number >= 0")
    return MachineInitial(
        machine_id=machine_id,
        free_at=free_at,
        blocked_reason=reason.strip(),
        build_units=units,
        off_machine_cool_hours=float(cool) if cool is not None else None,
    )


def _read_rows(path: Path, required: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        found = set(reader.fieldnames or [])
        missing = [column for column in required if column not in found]
        if missing:
            raise ValueError(f"{path}: missing columns: {', '.join(missing)}")
        rows: list[tuple[int, dict[str, str]]] = []
        for line_no, row in enumerate(reader, start=2):
            if row is None or all(not (value or "").strip() for value in row.values()):
                continue
            rows.append((line_no, row))
        return rows


def _split_tokens(
    value: str,
    separator: str,
    *,
    path: Path,
    line_no: int,
    column: str,
) -> tuple[str, ...]:
    text = (value or "").strip()
    if text == "":
        raise ValueError(f"{path}:{line_no}: {column} is empty")
    parts = tuple(part.strip() for part in text.split(separator))
    if any(part == "" for part in parts):
        raise ValueError(f"{path}:{line_no}: {column} has an empty entry")
    return parts


def _require_text(row: dict[str, str], column: str, path: Path, line_no: int) -> str:
    text = (row.get(column) or "").strip()
    if text == "":
        raise ValueError(f"{path}:{line_no}: {column} is empty")
    return text


def _require_int(row: dict[str, str], column: str, path: Path, line_no: int) -> int:
    text = _require_text(row, column, path, line_no)
    try:
        return int(text)
    except ValueError as exc:
        raise ValueError(f"{path}:{line_no}: {column} is not an integer ({text!r})") from exc


def _require_float(row: dict[str, str], column: str, path: Path, line_no: int) -> float:
    text = _require_text(row, column, path, line_no)
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"{path}:{line_no}: {column} is not a number ({text!r})") from exc
    if value < 0:
        raise ValueError(f"{path}:{line_no}: {column} must be >= 0 (got {value})")
    return value


def _require_due(row: dict[str, str], path: Path, line_no: int) -> datetime:
    """Combine due_date and due_time. Time zone is floor-local, so the result is naive."""

    date_text = _require_text(row, "due_date", path, line_no)
    time_text = _require_text(row, "due_time", path, line_no)
    try:
        due_date = datetime.strptime(date_text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"{path}:{line_no}: due_date must be YYYY-MM-DD ({date_text!r})") from exc
    parsed_time = None
    for pattern in ("%H:%M", "%H:%M:%S"):
        try:
            parsed_time = datetime.strptime(time_text, pattern)
            break
        except ValueError:
            continue
    if parsed_time is None:
        raise ValueError(f"{path}:{line_no}: due_time must be HH:MM ({time_text!r})")
    return due_date.replace(
        hour=parsed_time.hour,
        minute=parsed_time.minute,
        second=parsed_time.second,
    )
