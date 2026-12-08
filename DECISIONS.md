# Decisions

## M0

### Loader uses the stdlib `csv` module

`pandas` is a required dependency for later tables, and it is not used to read the two small CSVs. `csv` fails on a bad cell with the file and line number, and it does not coerce types. The packaged copies live in `printfloor/data/` so the package can be loaded without guessing the repo root.

### Ids stay in data files

`config.py` holds durations, weights, and calendars. `overrides.json` holds the Monday free times and the two customer-substitution offers. Rule code must not branch on an order id or a machine id. Tests may compare a loaded row to the CSV it came from.

### `use_alternatives` ships false

AGENT_PLAN §3 says a human decision that changes the customer's spec defaults to off. The sample JSON in that section shows `true`. The file follows the sentence, not the sample. The sweep can turn it on later and report the difference. Showing the floor does not rewrite any order.

### Virtual environment

Every Python command for this repo uses `.venv` at the repo root. Dependencies install there, not into the system interpreter. `.venv/` is gitignored.

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m printfloor.main show
.venv\Scripts\python.exe -m pytest
```

### CLI

`plan` and `replan` parse their arguments and exit 2 until those milestones. `show` is the M0 command; the plan's CLI did not name it.

### Locked after review (before M1)

Each line is the choice, then the alternative that was rejected.

1. **Order-driven dispatch.** Take the most urgent order, put it on the feasible machine with the earliest finish, then fill that build. While doing this, hold back capacity on a machine that is the only feasible home for some still-unscheduled order. Rejected: the plan's machine-first loop (earliest free machine grabs the best job it can run).
2. **SLS cool-down is a sweep axis.** Default `sls_cooldown_basis = full` (cool-down equals the whole print, warm-up included, so occupancy is 2×). The sweep also runs `excl_warmup` (cool-down equals the sintering term `0.10 * H` only). Rejected: locking `full` and never measuring the other reading.
3. **Dye batches stay inside one order.** Default `dye_pooling = off`. The sweep also runs `on` (parts from different orders may share a batch of 200). Rejected: pooling across customers as the only behaviour.
4. **SLA/DLP packing is a shelf/grid of footprints.** Six axis orientations, 2 mm gap, and a test that placements do not overlap and stay on the platform. The default pose is the lowest height whose footprint fits. `best_throughput` is the other sweep value, described below. Rejected: maximal-rectangles.
5. **Urgency and labour use the real blocks.** Support or depowder, a 70-minute paint unit, a 60-minute dye batch, and pack-only-when-complete. Rejected: total post-processing minutes divided by 3 technicians.
6. **`use_alternatives` stays false** unless a run asks for it. The sweep compares true and false. Rejected: the sample JSON that defaulted the flag to true.
7. **Formulas stay exact.** A duration is rounded up to the next minute only when a start or an unload is placed on the clock. Rejected: rounding the 8.68 h figure itself before it is placed.

### Corrections after M1

8. **The 35% bed-height lift applies only to a build that holds two or more parts.** One part that fits the axes is accepted at that geometric height. The same rule covers the duct (one part, over 35% of the envelope, accepted on end) and the battery bracket (one part, lowest face 120 mm, not lifted to 150 mm). Rejected: using `V / (0.35 * XY)` to raise a one-part build while still accepting a one-part build that breaks the 35% cap.

9. **`orientation_policy` is a sweep axis for SLA/DLP:** `{lowest_height, best_throughput}`. Default remains `lowest_height`. `best_throughput` tries each face-down pose (at most three) and keeps the one with the fewest total machine-hours. For five parts of 140×90×40 that is 5 builds and 21.0 h flat, or 2 builds and 16.4 h stood at 90 mm. Rejected: always keeping the lowest face.

10. **`VOLUME_SANITY` is info.** A hollow box is normal, and packing does not use `part_volume_cm3`. **`PAST_DUE` is not repeated as `CANNOT_MEET_DUE`.** **`OVERLOAD`** is one row per technology plus one for the technicians, including a row that still fits. The machine row leads with the longest indivisible build against the longest single-machine window, because a build cannot be split across machines. The pooled sum is the second number in the same sentence.

11. **The objective is one sum:** for each late order, `priority weight × (late penalty + late hours)`. On time scores 0. The penalty is 1 hour, so being late at all costs the same as one extra hour of that priority, and the weight multiplies both. A Rush order 0.5 h late scores 150. A Normal order 300 h late scores 301, so the long Normal slip is worse. Rejected: the plan's lexicographic order (weighted late count, then weighted hours, then changeovers, then makespan). That order never lets any number of Normal hours outweigh one late Rush order. The dispatch loop is still the heuristic in decision 1. The sum ranks finished options. It does not search the schedule.

12. **Two more sweep axes.** `rush_policy` is `{asap, defer}`. Default `defer`: do not place a build that would push an order with only one feasible machine past its due. The machine is not locked for the whole week; a build that still leaves that order on time is allowed. `asap` lets the most urgent order take the machine anyway. `packing_density` is `{0.30, 0.35, 0.40}`. Default stays 0.35. The fraction still lifts only a build that holds two or more parts. The full grid runs with the other axes at M5. M3's `plan` already accepts both settings.

13. **The SLS-1 contest is reported as three options, then the plan says which one it ran.** A: the rush first on the only machine, then the part that fits nowhere else. B: that part keeps the only machine, and the rush uses its other machine. C: the unique part first, and the rush waits for the same machine. The weighted sum scores only that pair, from print unload to due. On this floor the sum prefers A. `defer` still runs the option that keeps the only machine, because the sum does not count the other work that machine's alternative would have done.

### Not decided yet

Campaign timing for PA11 and TPU, and whether a 70-minute paint block is the right atomic unit, wait for a later milestone. M3 pays a material change when the loaded material differs. It does not yet batch PA11 and TPU to avoid a second clean.
