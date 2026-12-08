"""Loader smoke tests. Domain checks (fit, lateness, packing) are later milestones."""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import pytest

from printfloor.loader import DATA_DIR, load_floor, load_machines, load_orders, load_overrides
from printfloor.main import main
from printfloor.models import part_template

ROOT = Path(__file__).resolve().parents[1]


def test_packaged_csv_matches_exercise_inputs():
    for name in ("machines.csv", "orders.csv"):
        packaged = ROOT / "printfloor" / "data" / name
        original = ROOT / name
        assert packaged.read_bytes() == original.read_bytes()


def test_loads_every_row():
    machines, orders = load_floor()
    assert len(machines) == 6
    assert len(orders) == 40
    assert len({m.machine_id for m in machines}) == 6
    assert len({o.order_id for o in orders}) == 40


def test_orders_roundtrip_against_csv():
    _, orders = load_floor()
    by_id = {order.order_id: order for order in orders}
    with (DATA_DIR / "orders.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            order = by_id[row["order_id"]]
            expected_due = datetime.strptime(
                f"{row['due_date'].strip()} {row['due_time'].strip()}",
                "%Y-%m-%d %H:%M",
            )
            assert order.due == expected_due
            assert order.due.tzinfo is None
            assert order.qty == int(row["qty"])
            assert order.material == row["material"].strip()
            assert order.finish == row["finish"].strip()
            assert order.priority == row["priority"].strip()
            assert order.customer == row["customer"].strip()
            assert order.part_name == row["part_name"].strip()
            assert order.notes == (row["notes"] or "").strip()
            assert order.allowed_technology == tuple(
                part.strip() for part in row["allowed_technology"].split("|")
            )
            assert order.bbox_x_mm == float(row["bbox_x_mm"])
            assert order.bbox_y_mm == float(row["bbox_y_mm"])
            assert order.bbox_z_mm == float(row["bbox_z_mm"])
            assert order.part_volume_cm3 == float(row["part_volume_cm3"])
            assert "|" not in "".join(order.allowed_technology)


def test_machines_roundtrip_against_csv():
    machines, _ = load_floor()
    by_id = {machine.machine_id: machine for machine in machines}
    with (DATA_DIR / "machines.csv").open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            machine = by_id[row["machine_id"]]
            assert machine.technology == row["technology"].strip()
            assert machine.material_loaded == row["material_loaded"].strip()
            assert machine.status_at_0800_mon == row["status_at_0800_mon"].strip()
            assert machine.notes == (row["notes"] or "").strip()
            assert machine.materials_supported == tuple(
                part.strip() for part in row["materials_supported"].split(";")
            )
            assert machine.build_x_mm == float(row["build_x_mm"])
            assert machine.build_y_mm == float(row["build_y_mm"])
            assert machine.build_z_mm == float(row["build_z_mm"])


def test_list_fields_have_no_leftover_separators():
    machines, orders = load_floor()
    assert any(len(machine.materials_supported) > 1 for machine in machines)
    assert any(len(order.allowed_technology) > 1 for order in orders)
    assert all(";" not in name for machine in machines for name in machine.materials_supported)


def test_part_template_copies_geometry_not_quantity():
    _, orders = load_floor()
    order = orders[0]
    part = part_template(order)
    assert part.order_id == order.order_id
    assert part.bbox_x_mm == order.bbox_x_mm
    assert part.volume_cm3 == order.part_volume_cm3
    assert part.material == order.material


def test_overrides_cover_every_machine_and_known_orders():
    machines, orders = load_floor()
    overrides = load_overrides()
    assert overrides.use_alternatives is False
    assert set(overrides.machine_initial) == {machine.machine_id for machine in machines}
    known_orders = {order.order_id for order in orders}
    assert set(overrides.alternatives) <= known_orders
    assert overrides.alternatives
    for choices in overrides.alternatives.values():
        assert all(choice.needs_customer_confirmation for choice in choices)


def test_duplicate_order_id_raises(tmp_path: Path):
    source = (DATA_DIR / "orders.csv").read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    path = tmp_path / "orders.csv"
    path.write_text(lines[0] + lines[1] + lines[1], encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate order_id"):
        load_orders(path)


def test_duplicate_machine_id_raises(tmp_path: Path):
    source = (DATA_DIR / "machines.csv").read_text(encoding="utf-8")
    lines = source.splitlines(keepends=True)
    path = tmp_path / "machines.csv"
    path.write_text(lines[0] + lines[1] + lines[1], encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate machine_id"):
        load_machines(path)


def test_missing_column_raises(tmp_path: Path):
    path = tmp_path / "orders.csv"
    path.write_text("order_id,customer\nORD-1,Acme\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing columns"):
        load_orders(path)


def test_show_prints_parsed_floor(capsys: pytest.CaptureFixture[str]):
    assert main(["show"]) == 0
    out = capsys.readouterr().out
    assert "Machines (6)" in out
    assert "Orders (40)" in out
    assert "use_alternatives: False" in out
    # Transcribed clock times and a past-due row are present, not dropped.
    assert "2027-01-11 10:30" in out
    assert "2027-01-08 17:30" in out
    assert "Castable Wax" in out


def test_plan_prints_the_schedule(capsys: pytest.CaptureFixture[str]):
    assert main(["plan"]) == 0
    out = capsys.readouterr().out
    assert "B001" in out
    assert "Option A" in out
    assert "ORD-1002" in out
