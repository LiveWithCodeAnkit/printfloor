# Assumptions

Append-only log. Later milestones add to this file; they do not quietly replace an entry.

## M0 — load path

1. **Notes and Monday status text are not interpreted by code.** `status_at_0800_mon` and `notes` are stored exactly as written (trimmed). Anything a human must decide from that prose is typed into `printfloor/overrides.json`.

2. **Monday availability was transcribed, not parsed.** SLA-2 is free at 10:30 because the status says the R&D job cannot be cancelled. SLS-1 is free at 09:00. The build cooling in SLS-1 is not one of the 40 open orders. The other four machines are free at 08:00. If that reading is wrong, edit `machine_initial` — do not teach the loader to read the sentence.

3. **Customer substitutions are loaded and left off.** ORD-1008 (SLA / Standard Grey) and ORD-1029 (DLP / Rigid White) are recorded with `needs_customer_confirmation: true`. `use_alternatives` is false, so those orders stay on the material and technologies in `orders.csv`.

4. **List separators.** Materials split on `;`. Allowed technologies split on `|`. Tokens are trimmed. An empty token is an error.

5. **Due instant.** `due_date` and `due_time` combine into one naive datetime. There is no time zone; the clock is the floor's local time. Every current row is 17:30.

6. **Quantity is not exploded.** A part template holds the bounding box once. The order holds the count. Builds will later store `(order_id, qty)` pairs.

7. **A blank notes cell is an empty string.** The order is kept.

8. **Durations will be rounded up to the next minute** when they are placed on the clock (later). The README formulas stay in decimal hours until that step. No safety margin is subtracted in the urgency estimate until someone names one (`URGENCY_SAFETY_MARGIN_HOURS = 0`).

9. **Thresholds that the README does not give.** Huge-order quantity flag starts at more than 100 pieces. Volume-sanity warns when part volume is under 5% of the bounding-box volume, or greater than that box. Both are flags only.

10. **MJF unit count.** Every MJF machine is assumed to have 2 build units and 6 h off-machine cooling, because that is what the only MJF note says. `overrides.json` can set `build_units` or `off_machine_cool_hours` on one machine when that stops being true.

11. **Changeover class follows the machine's own material list.** SLA and DLP swaps are 30 minutes. An SLS machine that lists more than one material needs the 8 h clean. A machine that lists one material has no changeover. This is not implemented yet; the numbers are in `config.py` so it does not get hard-coded per id later.

12. **`printfloor/data/*.csv` are copies** of the exercise files at the repo root. Tests fail if the copies drift.

## M1 — findings

13. **As-given means the stated Z is up.** A 90° turn in the plane is still as-given. `FITS_ONLY_ROTATED` means no feasible machine can use that height, and at least one can if another face is down.

14. **One part that fits the axes is allowed** even when its bounding box is more than 35% of the envelope. The 35% rule limits extra parts in the same powder build. Rejecting that single part would mark the 420×310×250 duct as impossible, and the plan's own example says it fits on end.

15. **SLA/DLP build height is the lowest pose that fits**, then a shelf/grid with a 2 mm gap. A grille that is 120×120×8 stays flat, so only one fits on a 145 mm platform. A taller pose that would fit more parts is not used once a lower pose fits.

16. **`CANNOT_MEET_DUE` is an empty-floor lower bound.** One order, the feasible machine that packs it soonest, no queue, SLS cool-down basis `full`, dye batches for that order only. The operator window and the technician shift (lunch 12:00–13:00) are applied. Operators are still unlimited. Work uses the real blocks (support or depowder, paint, dye batch, then QC), not total minutes divided by 3 as the only number. The parallel bound `ceil(total / 3)` is one lower bound; the last part's own chain is the other; the later of the two is used.

17. **`NEEDS_CHANGEOVER` means every feasible machine is loaded with something else**, including a 30-minute resin swap, not only the 8 h SLS clean.

18. **`MATERIAL_TECH_MISMATCH` is only raised when some other allowed technology can run the material.** If none can, the finding is `NO_MACHINE_MATERIAL` alone.

19. **Huge-order labour is the lighter feasible technology's total technician-minutes**, QC included, compared with one 8-hour technician-day. It is not divided by 3.

20. **Durations are rounded up only when placed** on a start, unload, or technician block. `print_hours` stays exact (8.68 h for 96 mm SLA is still 8.68). That placement is what the M0 note called "later".

## After M1

21. **A one-part powder build does not get the 35% height lift.** Item 14 still allows that part when the box exceeds 35% of the envelope. Two or more parts in one build still use `max(part height, ceil(V / (0.35 * XY)))`, and that height must be within Z or the build is split.

22. **`OVERLOAD` capacity is wall-clock time** from each machine's `free_at` until the due time. Machines run overnight, so the window is not subtracted. SLA/DLP hours in that check use `best_throughput`. At most one changeover is added per technology. Orders already past due are left out. Technician capacity stops at 17:00 even when the due time is 17:30.

23. **An atomic technician task stays inside one shift segment.** Splittable lower-bound minutes may pause for lunch and continue; a placed 60-minute task at 11:30 starts at 13:00.

## M3 — dispatch

24. **M3 lateness is print unload versus the due time.** Technician packing is not applied yet, so a packed time can only be later. The conflict scores use that unload.

25. **A powder build is filled only with parts that fit at the seed height.** Adding them does not raise the build. On SLA/DLP a taller companion is added only when the seed still unloads by its due. A one-part build that already exceeds the packing fraction is not given extra parts.

26. **`OVERLOAD` compares one build with one machine.** The longest indivisible build is set against the longest single-machine window before the due time. The sum of the machines is a second number in the same row. An OK technology is still listed. Technician capacity is its own row and is not called a machine window.

27. **A one-machine order does not lock that machine for the week.** Another build is refused there only when the owner can still finish and this build would push it past its due. Urgency uses the full order quantity, so a half-finished order does not drop behind a less urgent one and cause a material swap.

28. **Lateness uses parts-ready.** This supersedes item 24 for the score. MJF adds the off-machine cool after unload. SLS does not add a second cool.

29. **A foreign part is filler only when the build finishes that order or removes a later build of it.** This supersedes item 25. A one-part scrap of a large order does not get a slot.

30. **A long exclusive order is quantity 1, one feasible machine, and occupancy of at least 24 h** (`LONG_BUILD_HOURS`). The threshold is not an order id. `yield_long` waits to place it. `alt_machine` will not put a different order on its machine when that other order has somewhere else to go.

31. **Idle hours stop at Saturday 20:00.** The window starts at the machine's Monday free time. Time after the horizon is spill. Overlapping busy intervals are merged.

32. **`use_alternatives` true takes the first offer** in overrides for that order and prints the order in that material. The order is kept. The report says confirmation is required.

33. **Dye pooling on runs one shared batch at a time** for parts whose prep is already done. It does not wait for a later order to fill the 200. Pooling off keeps each order's batches to itself.

34. **An order whose parts are ready after 17:00 and whose due is still that afternoon** is a technician-gap. The bench is closed, so the pack misses. That is labour-limited, not a print miss, when the parts themselves were ready before the due time.

35. **The schedule that is printed uses packing fraction 0.35.** 0.30 and 0.40 are measured and shown. They are not selected. Cool-down `full` and substitutions off are fixed the same way.

36. **Each order contributes at most 24 late hours to the score.** The weight still multiplies that. A second profile with every priority weighted 1 is only a sensitivity row.

37. **Replan does not insert a blackout in the middle of a free machine.** If `now` is inside the down window, the machine's next free time is the end of the window. Builds that started earlier on a machine that is still up are kept as they are.

38. **Hours past 24 still add `0.05 × weight` per hour.** The first 24 late hours are unchanged. Slope 0 is measured on the same schedule. It is not a second plan.

39. **`fill_%` is the build, not the whole machine.** Powder: bounding-box mm³ / (height × bed XY). Platform: footprint area / platform area. The 35% rule is the powder ratio, and only when the build holds two or more parts.

40. **Replan build ids start at `R-B001`.** Frozen and scrapped ids stay as they were. A new build never reuses them.

41. **A start and an unload each need an operator only when a headcount and a handling time are both set.** The default is no queue. Handling that would end after 20:00 moves to the next morning at 08:00. Frozen visits at or after `now` stay where they were and occupy the queue.
