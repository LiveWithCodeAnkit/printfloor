"""Numeric rules and calendar constants.

Every duration and weight the planner will use lives here. Machine ids and
order ids do not. README.md states the floor rules; AGENT_PLAN.md §2 and §4
fix the readings this prototype will implement until a reviewer changes them.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
from typing import Literal

# --- Calendar (AGENT_PLAN §0.6, README "Monday 11 January 2027, 08:00") ---

PLAN_START = datetime(2027, 1, 11, 8, 0)
HORIZON_END = datetime(2027, 1, 16, 20, 0)

# Monday=0 … Saturday=5. Sunday is not a working day (README dispatch: Mon–Sat).
WORKING_WEEKDAYS = frozenset({0, 1, 2, 3, 4, 5})

# Operators start and unload builds only inside this window (README lines 32).
# 20:00 is inside the window; 20:30 is not (AGENT_PLAN §7).
OPERATOR_WINDOW_START = time(8, 0)
OPERATOR_WINDOW_END = time(20, 0)

# Same visit may unload a finished build and start the next one (AGENT_PLAN §2.2).
UNLOAD_MINUTES = 0

# None means starts and unloads are not queued. A finite headcount queues them
# only when HANDLING_MINUTES is positive. Zero minutes leaves the plan unchanged.
OPERATOR_CONCURRENCY: int | None = None
HANDLING_MINUTES = 0

# Post-processing team (README line 33). Lunch clock time is not in the README;
# AGENT_PLAN §2.5 sets 12:00–13:00. A technician-day is 8 hours after that lunch.
TECHNICIAN_COUNT = 3
TECHNICIAN_SHIFT_START = time(8, 0)
TECHNICIAN_SHIFT_END = time(17, 0)
LUNCH_START = time(12, 0)
LUNCH_END = time(13, 0)
TECHNICIAN_DAY_MINUTES = 8 * 60

# Official on-time rule vs the hour technicians actually stop (AGENT_PLAN §2.5).
ON_TIME_PACKED_BY = time(17, 30)
COURIER_COLLECT = time(18, 0)

# Computed durations are rounded up to this many minutes when placed on the clock
# (AGENT_PLAN §0.6). The print-time formulas themselves stay in decimal hours.
DURATION_RESOLUTION_MINUTES = 1


# --- Print time (README lines 24–29, AGENT_PLAN §2.1) ---

HeightMode = Literal["tallest_part", "packed_bed"]


@dataclass(frozen=True)
class PrintRule:
    """Hours on the machine for one build.

    print_hours = base_hours + hours_per_mm * H

    For SLA, DLP, and MJF the machine is occupied for print_hours.
    For SLS, occupancy_multiple 2 is the "full" cool-down basis: cool-down
    equals the whole print, warm-up included. The "excl_warmup" basis is
    applied in timing.py and is a sweep option, not this default.
    """

    base_hours: float
    hours_per_mm: float
    occupancy_multiple: float
    height_mode: HeightMode


# Default SLS reading (AGENT_PLAN §2.1). The sweep also tries excl_warmup:
# cool-down equals the sintering term only (hours_per_mm * H), not the 2 h warm-up.
CooldownBasis = Literal["full", "excl_warmup"]
SLS_COOLDOWN_BASIS: CooldownBasis = "full"

# SLA/DLP face choice. Default keeps the shortest pose. The sweep also tries
# the pose with the fewest total machine-hours.
OrientationPolicy = Literal["lowest_height", "best_throughput"]
ORIENTATION_POLICY: OrientationPolicy = "lowest_height"
ORIENTATION_POLICIES = ("lowest_height", "best_throughput")

PRINT_RULES: dict[str, PrintRule] = {
    "SLA": PrintRule(1.0, 0.08, 1.0, "tallest_part"),
    "DLP": PrintRule(0.5, 0.02, 1.0, "tallest_part"),
    "SLS": PrintRule(2.0, 0.10, 2.0, "packed_bed"),
    "MJF": PrintRule(1.5, 0.07, 1.0, "packed_bed"),
}

PLATFORM_TECHS = frozenset({"SLA", "DLP"})
BED_TECHS = frozenset({"SLS", "MJF"})

# SLA/DLP: gap between footprints. SLS/MJF: usable share of the envelope by
# bounding-box volume (README lines 26–29, AGENT_PLAN §2.3).
# packing_density is a sweep axis. 0.35 stays the default. The fraction lifts
# a powder build only when that build holds two or more parts.
PART_GAP_MM = 2.0
BED_PACK_FRACTION = 0.35
PACKING_DENSITIES = (0.30, 0.35, 0.40)


# --- Changeovers (README machine notes, AGENT_PLAN §2.4) ---
# Which machine uses which duration is decided from technology and from how
# many materials that machine lists. Ids are not listed here.
# SLA/DLP material swap is an operator action inside the window.
# A multi-material SLS clean is started in the window and then runs unattended.

RESIN_OR_VAT_SWAP_MINUTES = 30
SLS_FULL_CLEAN_HOURS = 8.0

# MJF cooling is off-machine. Unit count is the figure in the MJF machine note.
# A per-machine override may replace either value later (AGENT_PLAN §2.4).
MJF_OFF_MACHINE_COOL_HOURS = 6.0
MJF_BUILD_UNITS = 2


# --- Post-processing minutes (README lines 37–45, AGENT_PLAN §2.5) ---

SUPPORT_REMOVAL_MINUTES = 4
DEPOWDER_MINUTES = 1
SUPPORT_REMOVAL_TECHS = PLATFORM_TECHS
DEPOWDER_TECHS = BED_TECHS

# "Sanded + painted" is its own finish. 70 minutes is taken to include sanding.
FINISH_ADDED_MINUTES_PER_PART: dict[str, int] = {
    "Raw": 0,
    "Bead-blast": 2,
    "Sanded": 25,
    "Sanded + painted": 70,
}

DYE_FINISH_NAME = "Dyed black"
DYE_BATCH_MINUTES = 60
DYE_BATCH_MAX_PARTS = 200
# Default: one order's parts only. The sweep also tries pooling across orders.
DyePooling = Literal["off", "on"]
DYE_POOLING: DyePooling = "off"
# When a batch is running, one technician is busy for the whole hour.
DYE_OCCUPIES_TECHNICIAN = True

QC_PACK_MINUTES_PER_ORDER = 10

# Per-part work is grouped into blocks no longer than this. A painted part is
# one atomic block of FINISH_ADDED_MINUTES_PER_PART["Sanded + painted"] (70).
POST_TASK_CHUNK_MINUTES = 60


# --- Objective and urgency (AGENT_PLAN §4.1, §4.2) ---
# A late order scores
# weight * (LATE_PENALTY_HOURS + min(h, cap) + LATE_TAIL_EPS * max(0, h - cap)).
# The cap stops one impossible Rush from buying other orders. The small slope
# still prefers 30 h late over 150 h late when the late count does not change.
# eps 0 is a sensitivity row. The cap of 48 h is the other sensitivity row.

PRIORITY_WEIGHTS: dict[str, int] = {"Rush": 100, "High": 10, "Normal": 1}
WEIGHT_PROFILES: dict[str, dict[str, int]] = {
    "default": PRIORITY_WEIGHTS,
    "equal": {"Rush": 1, "High": 1, "Normal": 1},
}
PRIORITY_BONUS_HOURS: dict[str, float] = {"Rush": 48.0, "High": 12.0, "Normal": 0.0}
LATE_PENALTY_HOURS = 1.0
LATE_HOUR_CAP = 24.0
LATE_HOUR_CAPS = (24.0, 48.0)
LATE_TAIL_EPS = 0.05

# asap: the most urgent order may take a machine that is the only home of a
# later order. defer: refuse a build that would push a still-savable one-machine
# order past its due. alt_machine: an order that can run elsewhere does not take
# that only machine (the taller pose on the other machine). yield_long: a
# one-part order that occupies its only machine for LONG_BUILD_HOURS or more
# waits until other orders that fit there are placed, and may finish late.
# `plan` with no flags re-scores the README-legal rows and prints the fewest late orders.
RushPolicy = Literal["asap", "defer", "alt_machine", "yield_long"]
RUSH_POLICIES = ("asap", "defer", "alt_machine", "yield_long")
# Starting point for a single plan() call. `printfloor plan` with no flags
# re-scores only the README-legal rows (35%, cool-down full, alternatives off)
# and prints the fewest-late schedule, not the uncapped weighted one.
RUSH_POLICY: RushPolicy = "defer"
LONG_BUILD_HOURS = 24.0

# Subtracted inside the urgency estimate. 0 until a reviewer names a real buffer.
URGENCY_SAFETY_MARGIN_HOURS = 0.0


# --- Data-quality thresholds (AGENT_PLAN §3). Flags only; nothing is dropped. ---

# Quantity above this, or post-processing labour above one technician-day.
HUGE_ORDER_QTY = 100

# part_volume_cm3 / bounding-box volume. Below this, validate.py will warn.
VOLUME_RATIO_WARN_BELOW = 0.05
