# AGENT_PLAN.md — Print-Floor Scheduler (Python)

The choices the code actually runs are in `DECISIONS.md`. Where this file still describes a lexicographic objective (§4.1), a machine-first loop (§4.3), a 35% lift on every powder build, or lowest-height as the only SLA pose, `DECISIONS.md` is the authority.

You are a senior engineer building a **take-home prototype**: a weekly production planner for a 3D-printing service bureau. Read `README.md`, `machines.csv`, `orders.csv` first. Then follow this plan **milestone by milestone**. After each milestone: run tests, show me the output, and wait for my "go" before the next one.

**Judging criteria (design for these):** clear problem breakdown, noticing data problems, questioning assumptions, explicit trade-offs, explainable output. A simple, correct, explainable planner beats a clever one. No black-box solvers.

---

## 0. Ground rules

1. Python 3.11+. Dependencies: `pandas`, `matplotlib`, `pytest` only. No network calls.
2. **No order IDs or machine IDs hard-coded in logic.** Rules live in `config.py` / `overrides.yaml` (or `.json`). The reviewer will change the situation on a live call (machine breakdown, new rush order, different shift hours), so everything must be parametric and re-runnable.
3. **Never silently drop or alter an order.** Anything infeasible, ambiguous or late is reported with a human-readable reason.
4. Every build and every late order gets a `reason` string (why this machine, why this time, why late).
5. Every assumption is written in `ASSUMPTIONS.md` (append as you go) and every non-obvious design choice with its alternatives in `DECISIONS.md`.
6. Time is `datetime`, minute resolution. Round computed durations **up** to the next minute. Week starts **Mon 2027-01-11 08:00**; horizon ends Sat 2027-01-16 20:00 (extend if needed, flag if work spills beyond).
7. Code must be readable by a human who has to explain it in 30 minutes. Short functions, docstrings stating the rule being implemented and which README line it comes from.

---

## 1. Project layout

```
printfloor/
  data/                 machines.csv, orders.csv   (copy of inputs)
  overrides.json        explicit human decisions on ambiguous notes (see §4)
  config.py             all constants and rules
  models.py             dataclasses: Machine, Order, Part, Build, MachineState, PostTask
  loader.py             CSV -> models (trim, parse "A; B" and "A|B", dates)
  validate.py           data-quality + feasibility pre-pass -> Finding list
  geometry.py           orientation + fit checks, 2D platform packing, 3D bed packing
  timing.py             print time, occupancy, changeovers, operator-window helpers
  planner.py            build creation + machine dispatch (the core)
  postproc.py           technician calendar + post-processing + QC simulation
  scoring.py            objective function, scenario sweep, pick best
  report.py             CSV/JSON/MD outputs + Gantt chart
  replan.py             event handling: freeze the past, re-plan the future
  main.py               CLI
tests/                  pytest
out/                    generated outputs (git-ignored)
ASSUMPTIONS.md  DECISIONS.md  QUESTIONS.md  WRITEUP_DRAFT.md
```

CLI:
```
python main.py plan                       # full plan -> out/
python main.py plan --scenario sweep      # try several strategies, keep best
python main.py replan --now "2027-01-12 14:00" --event machine_down:SLS-1:2027-01-12T14:00/2027-01-13T08:00
python main.py replan --now "2027-01-12 09:00" --event new_order:path/to/extra_order.csv
python main.py replan --now ... --event due_change:ORD-1016:2027-01-12
```

---

## 2. Domain rules (implement exactly; put numbers in `config.py`)

### 2.1 Print time (hours; `H` = build height in mm)
| Tech | Print time | Machine occupied for |
|---|---|---|
| SLA | `1.0 + 0.08 * H` | print time |
| DLP | `0.5 + 0.02 * H` | print time |
| SLS | `2 + 0.10 * H`, then cool-down **equal to the print time, inside the machine** | `2 * (2 + 0.10 * H)` |
| MJF | `1.5 + 0.07 * H` | print time only (cooling is off-machine, see below) |

- SLA/DLP: `H` = tallest part in the build.
- SLS/MJF: `H` = build height of the packed bed (see §2.3).
- *Assumption to document:* "cool-down equal to print time" uses the full print time including warm-up.

### 2.2 Operator window
- Operators **start and unload** builds only **08:00–20:00** (Mon–Sat, configurable).
- A build may *run* outside the window, but its start and its unload snap forward to the next window time.
- Machine is "free" at **unload time**, not at print end. A build that finishes 03:00 sits until 08:00.
- Same operator visit can unload one build and start the next on the same machine (zero turnaround; configurable `unload_minutes`, default 0).
- Operator headcount is not given → assume unlimited (configurable `operator_concurrency=None`); list as a question.

### 2.3 Packing
- **SLA/DLP (2D):** parts sit flat on the platform; all parts in a build must be the same material. Allow the 6 axis permutations of each part's bounding box; choose the **lowest-height orientation whose footprint fits**. Pack footprints with a shelf / maximal-rectangles heuristic, allow 90° in-plane rotation, keep `part_gap_mm` (default 2) between parts. Build height = tallest part chosen height.
- **SLS/MJF (3D bed):** parts stack in 3D. Realistic packing = **35% of build envelope volume by bounding-box**. Model:
  - choose per-part min-height feasible orientation (footprint must fit `X×Y`, height ≤ `Z`);
  - `V = Σ bbox volume of all parts`;
  - `H = max( tallest chosen part height, ceil(V / (0.35 * X * Y)) )`, must be `≤ Z`;
  - a build is valid only if `H ≤ Z`. (Bounding-box volume is rotation-invariant; `part_volume_cm3` is NOT used for packing — keep it for a sanity check only.)
- **Rotation matters:** e.g. ORD-1017 (420×310×250) only fits SLS-1 (340×340×600) when stood on end. The fit check must try all 6 permutations.
- Parts of one order may be **split across several builds / machines** (quantity split). Several orders may share a build if material and technology are compatible.

### 2.4 Machines
- Materials: a machine can only print materials in `materials_supported`. One material per build.
- **Changeovers** (only when the next build's material ≠ `material_loaded`):
  - SLA / DLP: **30 min** swap (operator action → must start inside the window; it precedes the build start).
  - SLS-2: **8 h** full clean (operator starts it in window; runs unattended; build then starts at next window time after clean ends).
  - SLS-1 and MJF-1 support only PA12, so no changeovers.
- **Initial state at Mon 08:00:**
  - SLA-1: idle, Standard Grey. DLP-1: idle, Rigid White. SLS-2: idle, PA12. MJF-1: idle, PA12.
  - SLA-2: busy with an internal R&D job until **10:30** (uncancellable), then free (Tough loaded).
  - SLS-1: cooling a previous build; **free from 09:00** (unpack allowed 09:00). Contents unknown → assume not part of the 40 orders; list as a question.
- **MJF-1** has **2 build units**: print occupies the engine; after unload the build unit cools **6 h off-machine** (unit unavailable for those 6 h). The engine may start the next build immediately on the other unit. Max 2 builds "in flight" (printing or cooling) at once. Parts become available for depowdering at `unload + 6 h`.
- SLS parts are available after in-machine cool-down + unload.
- SLA/DLP parts are available at unload (no wash/cure step given → document assumption).

### 2.5 Post-processing (technicians)
- 3 technicians, **08:00–17:00 with a 1 h lunch** (assume 12:00–13:00; configurable), Mon–Sat.
- Per part: support removal 4 min (SLA/DLP) **or** depowdering 1 min (SLS/MJF).
- Finish adds: Bead-blast +2 min/part; Sanded +25 min/part; Sanded + painted +70 min/part (assume it includes sanding); Raw +0.
- **Dyed black:** +60 min per dye batch, up to 200 parts per batch. Batches may **pool parts from different orders** if ready at the same time (assume; document). A dye batch occupies one technician for the 60 min (config flag `dye_occupies_technician=True`).
- **QC and packing:** 10 min **per order**, after *all* parts of the order are post-processed. Needs a technician.
- Model each work unit as atomic on one technician, contiguous, inside a work segment (does not span lunch or end of day). Chunk per-part tasks into blocks of ≤60 min of work; painted parts are 70-min atomic units.
- Technician scheduling: priority order (§4.3), earliest feasible slot per technician, never before the parts' ready time.
- **Effective deadline:** an order is on time if **packed by 17:30 on its due date**. Because technicians stop at 17:00, QC/packing must realistically finish by **17:00**; treat 17:30 as the official rule but report orders finishing in 17:00–17:30 as "technician-gap" (can't happen under these shifts; document). Orders due on a Sunday/non-working day roll to previous working day (none in data, but handle).
- **Dispatch:** courier 18:00 Mon–Sat; nothing here changes the on-time rule but include `ships_on` in the report (packed day, or next working day if packed after 18:00).

---

## 3. Data quality & feasibility pre-pass (`validate.py`)

Return a list of `Finding(order_id, severity, code, message)`. Print them at the top of the report. Implement these generic checks (do **not** special-case IDs):

| Code | Check |
|---|---|
| `PAST_DUE` | due datetime < plan start (e.g. ORD-1005 due Fri 8 Jan) |
| `NO_MACHINE_MATERIAL` | no allowed machine supports the material (e.g. Castable Wax → ORD-1002) |
| `DOES_NOT_FIT` | no machine, in any of 6 orientations, can hold even one part |
| `FITS_ONLY_ROTATED` | fits only in a non-as-given orientation (e.g. ORD-1017) |
| `FITS_ONE_PER_BUILD` | only 1 part fits per SLA/DLP platform (e.g. ORD-1004) → many builds |
| `CANNOT_MEET_DUE` | lower bound: even alone, earliest machine, no queue, finish > due (e.g. rush ORD-1031: 60 h on SLS) |
| `NEEDS_CHANGEOVER` | only machine that can print it needs a material change (PA11 / TPU on SLS-2: 8 h) |
| `MATERIAL_TECH_MISMATCH` | allowed technology listed but its machines don't support the material (e.g. ORD-1008 says DLP\|SLA but Rigid White is DLP-only) |
| `POSSIBLE_DUPLICATE` | same customer + part + dims + qty + due (ORD-1009 vs ORD-1035) — **warn, never merge or drop** |
| `HUGE_ORDER` | order > N parts or post-processing labour > 1 technician-day (flag capacity risk; e.g. 500 snap clips, 200 earbud tips) |
| `VOLUME_SANITY` | `part_volume_cm3` > bbox volume, or very small ratio (flag only) |
| `NOTE_PRESENT` | any non-empty `notes` is surfaced in the report so a human reads it |

### Overrides file (`overrides.json`)
Free-text notes must **not** be parsed with regex. Encode human decisions explicitly, default OFF where it changes the customer's spec, and flag when used:
```json
{
  "alternatives": {
    "ORD-1008": [{"tech": "SLA", "material": "Standard Grey", "needs_customer_confirmation": true}],
    "ORD-1029": [{"tech": "DLP", "material": "Rigid White", "needs_customer_confirmation": true}]
  },
  "use_alternatives": true
}
```
(The agent may keep IDs in this data file only, never in code.) Scenario sweep tests `use_alternatives` true/false and reports the difference in lateness.

---

## 4. Planner design (`planner.py`)

### 4.1 Objective (write it in `scoring.py`, explain in `DECISIONS.md`)
Minimise, in this order:
1. weighted late-order count — weights: Rush 100, High 10, Normal 1 (config)
2. weighted total tardiness in hours (same weights)
3. number of changeovers (esp. the 8 h SLS-2 clean)
4. makespan / idle machine time

Orders that are infeasible by data (no material, doesn't fit) are excluded from scoring but listed.

### 4.2 Urgency
For each order compute an **estimated post-processing labour** (§2.5) and an optimistic **latest print-ready time** `= due 17:00 − labour/3 technicians − QC − safety margin`. Urgency = `latest_print_ready − now − estimated_print_time`, minus a priority bonus (Rush 48 h, High 12 h, config). Lower = more urgent. Already-late orders get the lowest urgency.

### 4.3 Dispatch loop (machine-driven, event-based)
```
state: per machine {free_at, loaded_material, units for MJF}; pool of unscheduled (order, remaining_qty)
loop:
  pick the machine with the earliest free_at (snap to operator window)
  candidates = orders eligible for this machine (tech allowed, material supported, fits)
  seed = most urgent candidate; for each candidate seed evaluate "finish time incl. changeover"
         pick the seed minimising (priority-weighted urgency, then finish time)
  build = seed + fill: add other eligible same-material orders/parts in urgency order while
          they fit (geometry.py) AND (SLA/DLP only) adding them does not push the seed past its due
          (SLS/MJF fill is almost free in time -> fill greedily to the 35% cap)
  schedule build: start = snap(max(free_at, changeover end)); compute end, unload, ready
  update machine state; reduce remaining quantities
until pool empty
```
Rules and heuristics to implement and document:
- **SLS|MJF choice** is made implicitly: whichever machine frees first / finishes the seed earliest wins (MJF-1 is faster to turn around; SLS-1 is the only home for huge parts).
- **Special materials on SLS-2 (PA11, TPU):** treat as a *campaign*. Do not switch SLS-2 away from PA12 unless (a) its remaining PA12 work could go elsewhere, or (b) the special order's latest start is near. When switching, run PA11 and TPU builds consecutively to avoid a second 8 h clean; start the clean at the end of an operator day so it runs overnight. Test variants in the sweep: `special_first`, `special_last`, `special_when_urgent`.
- **Partial builds** are allowed (don't wait to fill a build) because machines are scarce and deadlines are tight; test `min_fill` thresholds in the sweep.
- **Infeasible-by-deadline orders** are still scheduled (ASAP, after orders that can still be saved) and marked late with the earliest finish time. Never delete them.
- Do **not** pre-assume overnight/weekend capacity: machines run 24 h but loading is windowed, so schedule long builds to start late in the window (e.g. 19:00) and unload at 08:00.

### 4.4 Scenario sweep (`scoring.py`)
Run the whole pipeline (planner + postproc + score) over a small grid:
`priority_bonus ∈ {low, default, high}`, `special_material_strategy ∈ {first, last, urgent}`, `use_alternatives ∈ {false, true}`, `fill_policy ∈ {greedy, seed_protect}`. Keep the best, save a `out/scenarios.csv` comparing all runs (score, #late, weighted tardiness, changeovers). This table is gold for the write-up (shows trade-offs with numbers).

### 4.5 Interaction between print and post-processing
Post-processing is a **real bottleneck** (24 technician-hours/day; sanded + painted alone ≈ 37 h). After the first plan, run `postproc`, find orders whose finish is late **because of post-processing**, and re-rank their urgency (boost) for one more planner pass (max 2 iterations). Report which orders are print-limited vs labour-limited.

---

## 5. Outputs (`report.py`) — all into `out/`

1. `builds.csv`: `build_id, machine, tech, material, changeover_start, changeover_end, start, print_end, unload, parts_ready, H_mm, fill_%, n_parts, contents ("ORD-1001:24; ORD-1010:10"), reason`
2. `orders.csv`: `order_id, customer, priority, due, packed_at, late?, hours_late, ships_on, builds_used, bottleneck (print|labour|data), reason`
3. `postproc.csv`: technician task list (tech, start, end, order, step, parts/minutes)
4. `findings.csv` + top-of-report summary of data issues (§3)
5. `schedule.json`: machine-readable full schedule
6. `gantt.png`: one row per machine (builds, changeovers, cooling) + one row per technician; late orders marked in red
7. `summary.md`: 1-page result: # on time, # late, which and why, machine utilisation, technician utilisation, changeovers used
8. `scenarios.csv` (if sweep)

A `build_id` must be stable and deterministic across runs (seeded, no randomness).

---

## 6. Replan (`replan.py`)

Events: `machine_down(machine, start/end)`, `new_order(csv)`, `due_change(order, new_due)`, `shift_change(technicians, hours)`.
Procedure: load previous `schedule.json`; **freeze** every build with `start < now` (cannot be cancelled), keep their machine occupancy, update remaining quantities; apply the event; run planner from `now`; output a **diff** (`out/replan_diff.md`: moved builds, newly late orders, orders saved). A broken machine kills any in-progress build on it (parts lost → quantity returns to pool) unless the event says otherwise.

---

## 7. Tests (`tests/`) — write them first where possible

Hand-calculated expectations:
- SLA, tallest 96 mm → `1 + 0.08*96 = 8.68 h`; DLP 62 mm → `0.5 + 0.02*62 = 1.74 h`.
- SLS build H = 280 → print `30 h`, occupancy `60 h`; MJF H = 100 → `8.5 h`.
- Geometry: ORD-1017 bbox fits SLS-1 only with rotation; fits no other machine. A 120×120 part: exactly 1 per 145×145 SLA platform.
- A build is rejected if SLS packing needs `H > Z`.
- Operator window: a build ready at 03:00 unloads at 08:00; a start requested at 20:30 moves to next day 08:00.
- SLS-2 PA12→TPU changeover: clean 8 h, started at 19:00 ends 03:00, build starts 08:00.
- MJF-1: third build cannot start until a unit has finished its 6 h cooling.
- Post-processing labour: 12 parts SLA "Sanded + painted" = `12*(4+70) = 888 min` before QC. Dyed black pool: 548 parts all ready together → 3 dye batches.
- Technician calendar: no task spans lunch or 17:00; max 3 concurrent tasks.
- Validate: Castable Wax → `NO_MACHINE_MATERIAL`; past-due flagged; duplicate surgical guides flagged but both kept.
- Determinism: two runs produce identical `builds.csv`.
- Invariants over the final schedule (property-style): no machine overlap; every start/unload inside the operator window; every order's quantity fully assigned exactly once; no build exceeds machine envelope; material loaded/changeover consistency.

---

## 8. Documents the agent must also draft (from the *actual* results; I will rewrite in my own words)

- `WRITEUP_DRAFT.md` (≤2 pages): approach, assumptions, trade-offs (with numbers from `scenarios.csv`), data worries, what I'd do next.
- `QUESTIONS.md`: grouped questions for the **production manager** and the **customer**. Must include at least: contents of the SLS-1 cooling build; operator headcount; whether orders can ship partial; whether painting/drying can run in parallel; lunch time; Sunday work; whether dye batch needs a technician for the full hour; whether PA12 powder / material changes affect warranty on SLS-2; ORD-1031 (is SLS truly required? can it slip?); duplicates (ORD-1009/1035); ORD-1002 material (Castable Wax not available); ORD-1008/1029 substitution; ORD-1005 (already late — what was promised?); packing gap between parts; can SLA parts be tilted; real vs bounding-box packing density; whether the 35% rule applies to both SLS and MJF.
- `README_RUN.md`: how to run in 3 commands, how to run tests, how to run a replan example.

---

## 9. Milestones (stop and show output after each)

- **M0** Scaffold, `config.py`, models, loader; `pytest` runs (empty). Show parsed machines/orders.
- **M1** `validate.py` + findings report on the real data. Show the findings table (I will check it against what I noticed).
- **M2** `geometry.py` + `timing.py` with tests (§7 geometry/timing items green).
- **M3** `planner.py` basic dispatch (no post-processing). Print builds table and machine Gantt (text).
- **M4** `postproc.py` + technician calendar; orders.csv with real packed times and late flags.
- **M5** Scoring, scenario sweep, labour-limited re-rank loop. Show `scenarios.csv`.
- **M6** `report.py` outputs + `gantt.png` + `summary.md`.
- **M7** `replan.py` + two demo events (SLS-1 down Tue 14:00; new rush order Tue 09:00) with diff.
- **M8** Invariant tests, determinism, docs drafts, README_RUN. Final checklist run.

## 10. Definition of done

- `python main.py plan --scenario sweep` runs in under 30 s and writes all outputs.
- All invariant tests pass; no unexplained late order; every finding has a plain-English message.
- No ID-specific logic in `*.py`.
- A reviewer can answer "why did order X go on machine Y at time T?" from `builds.csv` alone.
