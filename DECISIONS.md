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

14. **Lateness is parts-ready, not unload.** MJF parts are ready at unload plus the 6 h off-machine cool. SLS cool-down is already inside the occupancy, so those parts are ready at unload. An order the unload clock calls on time can still be late after cooling. The empty-floor pair scores in the first draft of this item were 2065.50 / 5150.00 / 11550.00. Those two larger figures are superseded by item 24: with the 24 h cap and the 0.05 tail they are 2632.50 and 2952.50. Option A stays 2065.50.

15. **There is no locked `rush_policy` default.** The full week is scored for `asap`, `defer`, `alt_machine`, and `yield_long`, and for both orientation policies. `alt_machine` sends an order that can run elsewhere off the only machine of a one-part order whose occupancy is at least 24 h (the 280 mm pose). `yield_long` places that one-part order after other work that fits on its machine, and lets it finish late. Decision 12 recorded `defer` before this full-week score existed. The sentence that the printed plan is the lowest score, and that `defer` is not the default, is superseded by items 20, 21, and 28. The printed plan is `defer`.

16. **Filler parts join a build only when that build finishes their order, or the split removes one of their later builds.** A single leftover part stays with the order's own build. Decision 1 still fills a build; it does not scatter a large order for a gap of one.

17. **The sweep writes `out/scenarios.csv`.** Axes that change the print are rush policy, orientation, SLS cool-down basis, and packing density, crossed as rush × orientation and then the other axes on the winner. Dye pooling and `use_alternatives` are on that winner. `use_alternatives` true replaces the order with the first offer in overrides and the report says the customer must confirm. The file is generated, not a source file.

18. **Work past Saturday 2027-01-16 20:00 is spill.** The horizon is not extended. The report names the builds that are ready after it.

19. **Technicians are scheduled after the print plan.** Three people, atomic blocks, lunch, dye per order unless pooling is on, QC after that order's parts. An order is print-limited when the parts are not ready by the due time, or a free bench at parts-ready would still miss. It is labour-limited when that free bench would have made the due and the queue did not. Idle hours are the gaps from each machine's Monday free time to Saturday 20:00. Busy time outside that window is not idle.

20. **The printed plan stays inside the README.** Packing density 0.35, SLS cool-down `full`, and `use_alternatives` false are fixed for the schedule that is printed. Density 0.30 and 0.40 are a sensitivity table only. 0.40 packs past the "~35%" the README allows, so a score that uses it is not a plan the floor can run. Decision 12's sweep still records those values. It does not let them win.

21. **Late hours are capped at 24.** The first form of the score was `weight × (1 h + min(late_hours, 24))`, and hours past one day did not add. That flat sentence is superseded by item 24, which keeps the cap and adds a 0.05 slope. The uncapped sum in decision 11 made a Rush order that is late in every feasible plan (it is due Monday and takes more than Monday) worth about 100 points per extra hour, which is more than a dozen other late orders. A 48 h cap and equal weights are sensitivity rows, not the default. The report shows two legal plans: fewest late orders, and lowest capped score. The printed schedule starts as the fewest late orders. A one-pass reorder then tries those orders that are late by at most 24 h at the front of the queue, and keeps the result only when the late count falls. The search after that reorder is items 27 and 28.

22. **A technology's lower bound is not the hours the schedule spends.** The bound is work that cannot move to another technology, at `best_throughput`, past-due excluded, plus one changeover. Actual hours are every build start-to-unload on that technology, including flexible work, past-due work, extra changeovers, and builds taller than their parts. Idle time is reported beside that gap and is not part of it.

23. **Replan freezes a build whose start is already past, and scraps one that is still on a machine the event has taken down.** The parts of a scrapped build go back to the pool. A down window that contains `now` holds that machine until the window ends. A later window is also kept clear: a new build's occupancy is moved to the end of any window it would cross, and every window on that machine is kept, not only the last one named. Frozen work is not moved. Other machines are not held.

24. **Hours past the 24 h cap still count, a little.** The score is `weight × (1 + min(h, 24) + 0.05 × max(0, h − 24))`. Decision 21 stopped the 100th hour from buying other orders. It also made 30 h late and 150 h late the same number, so the planner had no reason to prefer the shorter slip. Slope 0 is a sensitivity row on the same builds. Rescoring those same builds does not change the late count. The local search in item 27 uses this score and can change which orders are late. That measured trade is item 28. The printed plan is still chosen as the fewest late orders, then the reorder, then that search. It is not a proven optimum.

25. **The technology table splits occupancy.** The lower bound is machine occupancy, not print time alone. For SLS that is print plus in-machine cool-down. The columns are print, in-machine cool-down, and wait-for-operator. "Wait" is only the operator snap. MJF's 6 h cool is after unload and is not in that cool column. `fill_%` on a powder build is bounding-box volume over that build's height times the bed, the same ratio as the 35% rule. A platform build reports footprint area over platform area.

26. **A removed order is a what-if, not a dropped order.** `what_if remove <id>` plans the week again without that order and reports the late count and the score. The order stays in `orders.csv`. New builds in a replan use `R-B` ids so they cannot collide with a frozen `B001`.

27. **Operators are unlimited unless the command says otherwise.** `None` operators, or 0 handling minutes, does not queue a start or an unload. `--operators N --handling-minutes M` allows N visits at once. Each visit lasts M minutes and must finish inside 08:00–20:00. The printed plan uses the default. One operator and 20 minutes is a sensitivity row and a flag, including on replan. After the printed plan, a local search tries leading each order that is already more than 24 h late, and keeps the try only when the score falls and the late count does not rise. That rule is unchanged. It can make a previously on-time order late.

28. **The published plan is the fewest-late legal row, then the reorder, then one accepted search move.** Eligible rows are density 0.35, cool-down `full`, substitutions off, dye off, cap 24, slope 0.05. On the current run that sweep winner is `defer` / `best_throughput`, 13 late, score 3799.13 before the later passes. The reorder cuts 13 to 10. The search then leads ORD-1031 and keeps the move: score 3510.07 to 2579.45, down 930.62. ORD-1017, ORD-1028, and ORD-1040 become newly late. ORD-1006, ORD-1010, ORD-1027, and ORD-1030 stop being late. The printed result is 30 on time, 9 late, and ORD-1002 unscheduled. This is the score's trade, not a proof that no better week exists.

### Not decided yet

Campaign timing for PA11 and TPU, and whether a 70-minute paint block is the right atomic unit, wait for a later milestone. M3 pays a material change when the loaded material differs. It does not yet batch PA11 and TPU to avoid a second clean.
