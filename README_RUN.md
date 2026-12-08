# Run the planner

Use the virtualenv in this folder. Do not use the system `python`.

```
.venv\Scripts\python.exe -m printfloor.main show
.venv\Scripts\python.exe -m printfloor.main validate
.venv\Scripts\python.exe -m printfloor.main plan
```

`show` prints the parsed floor. `validate` prints the findings and the capacity table. `plan` writes `out/` (builds, orders, post-processing, findings, `schedule.json`, `gantt.png`, `summary.md`, `scenarios.csv`) and `recommendations.md`.

`sample_output/` is a copy of a finished run, including two replan diffs. A reviewer can read it without running the planner.

## Tests

```
.venv\Scripts\python.exe -m pytest
```

## Replan

`plan` has to run first, so `out/schedule.json` exists.

Machine down (SLS-1, Tuesday afternoon through Wednesday morning):

```
.venv\Scripts\python.exe -m printfloor.main replan --now "2027-01-12 14:00" --event machine_down:SLS-1:2027-01-12T14:00/2027-01-13T08:00
```

New rush order:

```
.venv\Scripts\python.exe -m printfloor.main replan --now "2027-01-12 09:00" --event new_order:examples/extra_rush.csv
```

Due date moved (date only means 17:30):

```
.venv\Scripts\python.exe -m printfloor.main replan --now "2027-01-12 09:00" --event due_change:ORD-1019:2027-01-16
```

Each command prints the diff and writes `out/replan_diff.md`. Builds that already started keep their ids. Builds planned from `now` are numbered `R-B001`, `R-B002`, … so they do not collide with a frozen `B001`.

## Leave one order off the floor

```
.venv\Scripts\python.exe -m printfloor.main what_if remove ORD-1031
.venv\Scripts\python.exe -m printfloor.main what_if remove ORD-1017
```

The order stays in `orders.csv`. The command plans the week again with the printed rules and reports the late count and the score.

## One operator

The printed plan does not queue starts. Unlimited operators and 0 handling minutes leave it unchanged.

```
.venv\Scripts\python.exe -m printfloor.main plan --operators 1 --handling-minutes 20
```

Only that many start and unload visits can happen at once, and each visit must finish inside 08:00–20:00. The same flags work on `replan`. On the unconstrained dispatch the late count is 13. With one operator and 20 minutes it is 16, then 14 after the reorder. The printed plan, which does not queue visits, has 9 late orders after the local search.

SLS cool-down `excl_warmup` is a sensitivity row in `scenarios.csv`, not a replan event. The printed plan uses `full`.

The manager note is written to `out/recommendations.md` when you run `plan`. The copy committed for a reviewer is `sample_output/recommendations.md`.
