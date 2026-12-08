# What to tell the manager

The printed schedule is the one with the fewest late orders, inside the README: packing 35%, SLS cool-down equal to the full print, and no customer substitution.
It is `defer` with `best_throughput`. Late orders: 11. Capped score: 3536.13.
The lowest capped score in that same legal set is `defer` / `best_throughput`, late 13, score 3791.97.
Past 24 h the score still rises, at 0.05 per hour times the weight. That is too small to justify making another order late. It is large enough that 150 h late costs more than 30 h late.
Reorder: scheduling the 3 orders that are late by at most 24 h first cut the late count from 13 to 11.

Already late in both plans: ORD-1031 is due 2027-01-11 17:30 and packed 2027-01-16 13:11 (115.7 h late) on this schedule, and it is also late on the lowest-score plan. Do not spend other customers to shave hours off these.

## Call today

| Order | Customer | Priority | Tell them |
|---|---|---|---|
| ORD-1005 | Nimbus Medical Devices | High | Packed 2027-01-15 10:46, 161.3 h after 2027-01-08 17:30. |
| ORD-1031 | Indus EV | Rush | Packed 2027-01-16 13:11, 115.7 h after 2027-01-11 17:30. |

## Call this week

| Order | Customer | Priority | Tell them |
|---|---|---|---|
| ORD-1022 | Tarang Audio | Normal | Packed 2027-01-13 11:14, 17.7 h after 2027-01-12 17:30. |
| ORD-1010 | Indus EV | Normal | Packed 2027-01-18 09:00, 111.5 h after 2027-01-13 17:30. |
| ORD-1012 | Pixelforge Studios | Normal | Packed 2027-01-16 09:28, 64.0 h after 2027-01-13 17:30. |
| ORD-1018 | Vayu Drones | Normal | Packed 2027-01-19 08:18, 134.8 h after 2027-01-13 17:30. |
| ORD-1021 | Sahyadri Auto Components | Normal | Packed 2027-01-18 09:10, 111.7 h after 2027-01-13 17:30. |
| ORD-1006 | Sahyadri Auto Components | Normal | Packed 2027-01-20 08:11, 134.7 h after 2027-01-14 17:30. |
| ORD-1019 | Lumen Lighting | Normal | Packed 2027-01-20 15:22, 141.9 h after 2027-01-14 17:30. |
| ORD-1027 | Indus EV | Normal | Packed 2027-01-20 14:10, 140.7 h after 2027-01-14 17:30. |
| ORD-1037 | Pixelforge Studios | Normal | Packed 2027-01-22 09:21, 159.8 h after 2027-01-15 17:30. |

## Overtime and outsourcing

Technician overtime after 17:00 does not save these late orders. They are print-limited: the parts are not ready by the due time, cooling included. A longer technician day only helps an order the bench itself made late.
ORD-1017 (Meridian Aero) is one part and fits only SLS-1. That build occupies the machine for 88.6 h and the order is packed 2027-01-15 10:54 (0.0 h late). Sending that one part to an outside machine with a tall enough Z frees those 88.6 h. 4 other late orders also use SLS-1; they are the ones that time could reach. It does not make a Monday-due build of 28 h finish on Monday.

fill_% in builds.csv is not the full-machine envelope. On a powder build it is bounding-box volume divided by that build's height times the bed area, written as a percent. The README 35% is this number for a build of two or more parts. A single part may sit above or below 35. On a platform build it is footprint area divided by the platform area, which is a different ratio.

Remove ORD-1031 and plan again with the same rules: 10 late among the orders that remain. The printed plan has 11 late, and this order is one of those late orders. Score 574.45 versus 3536.13. Orders that were late and finish on time without it: none. Orders that become late: none.
Remove ORD-1017 and plan again with the same rules: 7 late among the orders that remain. The printed plan has 11 late, and this order is on time on that plan. Score 3415.40 versus 3536.13. Orders that were late and finish on time without it: ORD-1006, ORD-1010, ORD-1021, ORD-1022, ORD-1027. Orders that become late: ORD-1015.

## Questions that move the plan

- Packing density 40% (README allows about 35%; this row is sensitivity only): 19 late orders, score 4214. The printed plan has 11 late orders, score 3536.
- Packing density 30% (README allows about 35%; this row is sensitivity only): 15 late orders, score 3911. The printed plan has 11 late orders, score 3536.
- SLS cool-down `excl_warmup` instead of `full`: 12 late orders, score 3539. The printed plan has 11 late orders, score 3536.
- Tail slope 0 on the same builds: 13 late orders, score 3011. Slope 0.05 on those builds is 13 late, score 3792. The printed plan, after the reorder, has 11 late orders.
- Operator headcount is not in the model. Starts are limited by the 08:00–20:00 window, not by how many people can stand at a machine. A real headcount would move every start that currently overlaps.

## Hours, so the 219-versus-129 question has a place to live

Machine-hours by technology. Lower bound = occupancy of work that cannot move,
at best_throughput, past-due excluded, plus at most one changeover.
For SLS, occupancy is print plus in-machine cool-down (2× print when the basis is full).
MJF cools off the machine, so its lower bound is print time. The 6 h after unload is not in this table.
Actual = print + in-machine cool-down + wait for an operator. Print is start to print-end.
Cool = in-machine cool-down. Wait = the machine is held only until an operator can unload.
Flexible = actual hours on a build that also holds an order which could run on another technology.
Past-due = actual hours on builds whose every order was already due before Monday.
Taller = occupancy above the tallest part's lowest face. best_throughput stands parts up on purpose.
Idle = free hours inside the week. It is not included in Actual.
tech      lower   actual    print     cool     wait   change     flex     past   taller     idle
SLA       129.2    199.7    134.3      0.0     65.4      6.0      0.0      8.7     29.2     55.8
DLP         8.5      7.4      7.4      0.0      0.0      1.0      0.0      0.0      2.6    123.6
SLS       139.4    459.0    205.3    205.3     48.4     24.0    310.4      0.0    135.4      0.0
MJF        89.6    233.8    141.8      0.0     92.0      0.0     82.4      0.0     47.3      6.2
Actual exceeds the lower bound when the schedule also prints work that could have moved, a past-due order is still printed, a build is taller than its lowest face, or the machine waits for an operator. Cool-down is already inside the SLS lower bound, so it is not that gap. Idle does not explain it.
