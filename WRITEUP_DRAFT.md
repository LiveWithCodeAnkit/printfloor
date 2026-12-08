# Week of 11 January 2027 — draft

Rewrite this. The numbers are from the run; the sentences are a draft.

The floor has 40 orders and six machines. One order, ORD-1002, asks for Castable Wax. No machine lists that material, so it is not scheduled and it is not in the late count. Of the 39 that are scheduled, 9 are late. The printed plan is packing density 0.35, SLS cool-down equal to the full print, substitutions off. Rush policy `defer`, orientation `best_throughput`. The late-hour cap is 24. Past the cap the score still rises at `weight × 0.05` per hour, which is not enough to make another order late and is enough that 150 hours late costs more than 30.

The reorder of orders that are less than a day late cuts 13 to 10. A local search then tries leading each order that is already past the cap, and keeps a try when the score falls and the late count does not rise. One of those tries was kept. The late count goes from 10 to 9. Score on the printed plan is 2579.45.

ORD-1031 (Indus EV, Rush) is due Monday 17:30 and packed Tuesday 12 January at 13:11, 19.7 hours late. It still cannot finish on Monday: the shortest build is 14 hours of print and 28 hours on the machine from 09:00. It is no longer the Saturday miss. Putting it earlier is what the search bought, and ORD-1017, which had been on time, is now packed 19 January, 86.7 hours late.

Powder machines are carrying about one and a half weeks more work than this week holds. On the Gantt, SLS-1, SLS-2, and MJF-1 are on time through Friday morning and red after that. The first four days are the week. Everything after Friday morning is backlog.

## What the score is doing

An earlier score charged the full late hours, with Rush at 100 points per hour. That spent about 17 other orders to shave time off ORD-1031, which cannot finish on Monday. The cap stops that. A flat cap then made 30 hours late and 150 hours late the same number, so the queue had no reason to prefer the shorter slip. The 0.05 slope changes the score of the same builds (3017.07 at slope 0, 3799.13 at slope 0.05) and does not by itself change the late count. The local search is what uses that score. It leads ORD-1031 and keeps the move. The score falls from 3510.07 to 2579.45, down 930.62. ORD-1017, ORD-1028, and ORD-1040 become newly late. ORD-1006, ORD-1010, ORD-1027, and ORD-1030 stop being late. The late count goes from 10 to 9. That is the score's trade. It is not proof that no better week exists.

Density 0.40 is outside the README's ~35%. It is a sensitivity row: 19 late. Density 0.30 is 15 late. Neither is the plan. The 35% lift applies only when a build holds two or more parts. One part keeps its geometric height, which is why ORD-1017 stays at 420 mm and ORD-1031 stays at 120 mm on SLS-1.

## Hours, without mixing cool-down and waiting

On this printed plan, SLS actual occupancy is 356.4 hours: print 160.8, in-machine cool-down 160.8, wait for an operator 34.8. Cool-down is not operator wait. The lower bound, 139.4 hours, is occupancy of work that cannot leave SLS, not the PA12 that can also run on MJF. MJF has no in-machine cool-down. Its 6 hours are after unload. MJF's operator-wait column is the snap to 08:00.

`fill_%` is bounding-box volume divided by that build's height times the bed, as a percent. That is the same ratio as the 35% rule. It is not the part volume divided by the whole machine envelope, which is why a short build used to read 0.5%. A platform build reports footprint area over platform area instead. A one-part build may sit above or below 35.

## Outsourcing

Removing ORD-1031 and planning again, with the same dispatch, reorder, and local search: 9 late among the orders that remain, score 549.00 instead of 2579.45. ORD-1017, ORD-1028, and ORD-1040 finish on time. ORD-1006, ORD-1010, ORD-1027, and ORD-1030 become late. The score falls mostly because a weight-100 order leaves the sum. The late count does not fall.

Removing ORD-1017: it is now late, and it holds SLS-1 for 91 hours. Without it, 7 orders are late instead of 9. ORD-1028 and ORD-1040 finish on time. ORD-1015 becomes late.

## What I would push back on, again

The plan as first written scored hours without a cap, packed at 40%, and applied the 35% height lift to a single part. The cap is there because an impossible Rush was buying other orders. The density stays at 0.35 because that is what the README allows. The lift stays off a one-part build because a part that fits the axes is a legal build.

One operator, with 20 minutes on every start and every unload, is a switch the printed plan leaves off. Unlimited operators and 0 minutes are why starts may still overlap. Turn it on and the same dispatch, before the reorder, has 15 late orders instead of 13. The printed plan, which does not queue those visits, has 9 late orders. A Sunday window, a real packing density instead of the bounding box, and a yes or no on the two substitutions (ORD-1008, ORD-1029) still move the week.

## If they change the week

These are the five moves, measured.

SLS-1 down from Tuesday 14:00 to Wednesday 08:00. Twenty-five builds that already started stay, including B001, which is now ORD-1031. The build still on SLS-1 (ORD-1010) is scrapped and its parts return to the pool. ORD-1006 becomes 86.7 hours late. Nothing that was late is saved. New builds are `R-B001` and on.

A new rush, ORD-2001, at Tuesday 09:00. It starts on MJF-1 as `R-B001`, packed with other PA12. No order becomes newly late. ORD-1040, which was late, finishes on time. The frozen `B001` stays `B001`.

ORD-1019's due moved to Friday 16 January. That order finishes on time. ORD-1006, ORD-1015, ORD-1027, and ORD-1036 become late. A later due is not free.

One operator and 20 minutes of handling. The queue is real: 08:00 can no longer start every free machine at once. Same rules, 13 late becomes 16, and the reorder then cuts that to 14. The printed plan does not use that queue. Its late count is 9. The command is `plan --operators 1 --handling-minutes 20`.

Cool-down as sintering only (`excl_warmup`), not the full print. That row has 12 late orders. The printed plan stays on `full`, at 9. The definition change is a different schedule, and it is not the one to defend as the floor plan.
