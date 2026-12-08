# Week of 11 January 2027 — draft

Rewrite this. The numbers are from the run; the sentences are a draft.

The floor has 40 orders and six machines. One order, ORD-1002, asks for Castable Wax. No machine lists that material, so it is not scheduled and it is not in the late count. Of the 39 that are scheduled, 11 are late. The printed plan is packing density 0.35, SLS cool-down equal to the full print, substitutions off. Rush policy `defer`, orientation `best_throughput`. The late-hour cap is 24. Past the cap the score still rises at `weight × 0.05` per hour, which is not enough to make another order late and is enough that 150 hours late costs more than 30.

ORD-1031 (Indus EV, Rush) is due Monday 17:30 and packed Saturday 16 January at 13:11, 115.7 hours late. The shortest build that fits is 14 hours of print and 28 hours on the machine, from 09:00. It cannot finish on Monday. It is late on both the fewest-late plan and the lowest-score plan.

Powder machines hafte se lagbhag 1.5 hafte ka kaam zyada le rahi hain. On the Gantt, SLS-1, SLS-2, and MJF-1 are on time through Friday morning and red after that. The first four days are the week. Everything after Friday morning is backlog.

## What the score is doing

An earlier score charged the full late hours, with Rush at 100 points per hour. That spent about 17 other orders to shave time off ORD-1031, which is late in every feasible plan. The cap stops that. A flat cap then made 30 hours late and 150 hours late the same number, so seven orders sat between 111 and 160 hours late with nothing in the score to prefer the shorter slip. The 0.05 slope is the fix. Rescoring the same builds at slope 0 and at slope 0.05 leaves the late count at 13. The reorder of the three orders that are late by at most a day then cuts 13 to 11. The slope changes the score (3011 at slope 0, 3792 at slope 0.05, 3536 on the printed plan). It does not change how many orders are late.

Density 0.40 is outside the README's ~35%. It is a sensitivity row: 19 late. Density 0.30 is 15 late. Neither is the plan. The 35% lift applies only when a build holds two or more parts. One part keeps its geometric height, which is why ORD-1017 stays at 420 mm and ORD-1031 stays at 120 mm on SLS-1.

## Hours, without mixing cool-down and waiting

SLS actual occupancy is 459 hours: print 205.3, in-machine cool-down 205.3, wait for an operator 48.4. The old "window" of 254 hours was cool-down plus that wait. The wait is the small number. The lower bound, 139.4 hours, is occupancy of work that cannot leave SLS (print plus in-machine cool-down), not print time alone, and not the PA12 that can also run on MJF. That flexible work is 310 hours of the actual. MJF has no in-machine cool-down. Its 6 hours are after unload. MJF's 92 hours of operator wait are the snap to 08:00, not a hidden cool.

`fill_%` is bounding-box volume divided by that build's height times the bed, as a percent. That is the same ratio as the 35% rule. It is not the part volume divided by the whole machine envelope, which is why a short build used to read 0.5%. A platform build reports footprint area over platform area instead. A one-part build may sit above or below 35.

## Outsourcing

Removing ORD-1031 and planning again: 10 late among the orders that remain, score 574 instead of 3536. No other late order becomes on time. The 28 hours it occupies are on Saturday, after the other misses. The score falls because a weight-100 order leaves the sum, not because the queue recovers.

Removing ORD-1017: the order itself is on time, and it holds SLS-1 for 88.6 hours. Without it, 7 orders are late instead of 11. ORD-1006, ORD-1010, ORD-1021, ORD-1022, and ORD-1027 finish on time. ORD-1015 becomes late. That is the outsourcing option that moves the week. Taking the duct off this floor is a capacity gift. Taking the rush off this floor is a customer conversation, not a capacity gift.

## What I would push back on, again

The plan as first written scored hours without a cap, packed at 40%, and applied the 35% height lift to a single part. The cap is there because an impossible Rush was buying other orders. The density stays at 0.35 because that is what the README allows. The lift stays off a one-part build because a part that fits the axes is a legal build.

Next: an operator headcount, if the floor has one. The model does not have it, so saying "one operator" does not change this plan, and it would if we added it. A Sunday window, a real packing density instead of the bounding box, and a yes or no on the two substitutions (ORD-1008, ORD-1029) move more than another pass of the same queue.

## If they change the week

These are the five moves, measured.

SLS-1 down from Tuesday 14:00 to Wednesday 08:00. Twenty-five builds are already started and stay. The build still on SLS-1 is scrapped and its parts return to the pool. ORD-1017, which was on time, is then packed Wednesday 20 January, 110.7 hours late. ORD-1006 and ORD-1027, which were late, finish on time. New builds are `R-B001` and on, so they do not reuse the frozen `B001`.

A new rush, ORD-2001, at Tuesday 09:00. It starts on SLS-2 at 09:00 as `R-B001`. The frozen `B001` on SLS-1 stays `B001`. ORD-1030 becomes 110.9 hours late. ORD-1006 is saved.

ORD-1019's due moved to Friday 16 January. That order, 141.9 hours late on the printed plan, is then on time. The queue uses the new slack, and ORD-1030, ORD-1036, and ORD-1039 become late. A later due is not free.

One operator. Nothing in the plan changes, because starts are not counted. Say that. Do not invent a new late count.

Cool-down as sintering only (`excl_warmup`), not the full print. That row has 12 late orders. The printed plan stays on `full`, at 11. The definition change is a different schedule, and it is not the one to defend as the floor plan.
