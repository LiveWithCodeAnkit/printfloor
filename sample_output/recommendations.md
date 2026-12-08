# What to tell the manager

The printed schedule is the one with the fewest late orders, inside the README: packing 35%, SLS cool-down equal to the full print, and no customer substitution.
It is `defer` with `best_throughput`. Late orders: 9. Capped score: 2579.45.
The lowest capped score in that same legal set is `defer` / `best_throughput`, late 13, score 3799.13.
Past 24 h the score still rises, at 0.05 per hour times the weight. That is too small to justify making another order late. It is large enough that 150 h late costs more than 30 h late.
Reorder: scheduling the 2 orders that are late by at most 24 h first cut the late count from 13 to 10. Local search tried leading each of 10 orders that are more than 24 h late. Accepted 1. Late count 10 then 9. led ORD-1031: score 3510.07 -> 2579.45 (down 930.62); newly late ORD-1017, ORD-1028, ORD-1040; no longer late ORD-1006, ORD-1010, ORD-1027, ORD-1030

Already late in both plans: ORD-1031 is due 2027-01-11 17:30 and packed 2027-01-12 13:11 (19.7 h late) on this schedule, and it is also late on the lowest-score plan. Do not spend other customers to shave hours off these.

## Call today

| Order | Customer | Priority | Tell them |
|---|---|---|---|
| ORD-1005 | Nimbus Medical Devices | High | Packed 2027-01-15 11:46, 162.3 h after 2027-01-08 17:30. |
| ORD-1031 | Indus EV | Rush | Packed 2027-01-12 13:11, 19.7 h after 2027-01-11 17:30. |

## Call this week

| Order | Customer | Priority | Tell them |
|---|---|---|---|
| ORD-1012 | Pixelforge Studios | Normal | Packed 2027-01-16 09:28, 64.0 h after 2027-01-13 17:30. |
| ORD-1018 | Vayu Drones | Normal | Packed 2027-01-21 15:24, 189.9 h after 2027-01-13 17:30. |
| ORD-1019 | Lumen Lighting | Normal | Packed 2027-01-20 15:22, 141.9 h after 2027-01-14 17:30. |
| ORD-1028 | Tarang Audio | Normal | Packed 2027-01-15 11:54, 18.4 h after 2027-01-14 17:30. |
| ORD-1017 | Meridian Aero | Normal | Packed 2027-01-19 08:13, 86.7 h after 2027-01-15 17:30. |
| ORD-1037 | Pixelforge Studios | Normal | Packed 2027-01-21 09:21, 135.8 h after 2027-01-15 17:30. |
| ORD-1040 | Saffron Toys | Normal | Packed 2027-01-16 15:10, 21.7 h after 2027-01-15 17:30. |

## Overtime and outsourcing

Technician overtime after 17:00 does not save these late orders. They are print-limited: the parts are not ready by the due time, cooling included. A longer technician day only helps an order the bench itself made late.
ORD-1017 (Meridian Aero) is one part and fits only SLS-1. That build occupies the machine for 91.0 h and the order is packed 2027-01-19 08:13 (86.7 h late). Sending that one part to an outside machine with a tall enough Z frees those 91.0 h. 3 other late orders also use SLS-1; they are the ones that time could reach. It does not make a Monday-due build of 28 h finish on Monday.

fill_% in builds.csv is not the full-machine envelope. On a powder build it is bounding-box volume divided by that build's height times the bed area, written as a percent. The README 35% is this number for a build of two or more parts. A single part may sit above or below 35. On a platform build it is footprint area divided by the platform area, which is a different ratio.

Remove ORD-1031 and plan again with the same dispatch, reorder, and local search: 9 late among the orders that remain. The printed plan has 9 late, and this order is one of those late orders. Score 549.00 versus 2579.45. Orders that were late and finish on time without it: ORD-1017, ORD-1028, ORD-1040. Orders that become late: ORD-1006, ORD-1010, ORD-1027, ORD-1030.
Remove ORD-1017 and plan again with the same dispatch, reorder, and local search: 7 late among the orders that remain. The printed plan has 9 late, and this order is one of those late orders. Score 3415.40 versus 2579.45. Orders that were late and finish on time without it: ORD-1028, ORD-1040. Orders that become late: ORD-1015.

## Questions that move the plan

- Packing density 40% (README allows about 35%; this row is sensitivity only): 19 late orders, score 4242. The printed plan has 9 late orders, score 2579.
- Packing density 30% (README allows about 35%; this row is sensitivity only): 15 late orders, score 3911. The printed plan has 9 late orders, score 2579.
- SLS cool-down `excl_warmup` instead of `full`: 12 late orders, score 3539. The printed plan has 9 late orders, score 2579.
- Tail slope 0 on the same builds: 13 late orders, score 3017. Slope 0.05 on those builds is 13 late, score 3799. The printed plan, after the reorder, has 9 late orders.
- One operator, 20 minutes on each start and each unload: 15 late orders against 13 when those visits may overlap. The printed plan does not queue them and has 9 late orders.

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
SLS       139.4    356.4    160.8    160.8     34.8     24.0    222.0      0.0     32.2      0.0
MJF        89.6    215.9    163.1      0.0     52.8      0.0     84.5      0.0     72.9     25.2
Actual exceeds the lower bound when the schedule also prints work that could have moved, a past-due order is still printed, a build is taller than its lowest face, or the machine waits for an operator. Cool-down is already inside the SLS lower bound, so it is not that gap. Idle does not explain it.
