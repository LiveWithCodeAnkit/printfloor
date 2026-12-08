# Week of 11 January 2027

Printed schedule: fewest late orders, defer, best_throughput, density 0.35, cool-down full.
On time: 30. Late: 9. Not scheduled (no machine for the material): ORD-1002.
Reorder: scheduling the 2 orders that are late by at most 24 h first cut the late count from 13 to 10. Local search tried leading each of 10 orders that are more than 24 h late. Accepted 1. Late count 10 then 9. led ORD-1031: score 3510.07 -> 2579.45 (down 930.62); newly late ORD-1017, ORD-1028, ORD-1040; no longer late ORD-1006, ORD-1010, ORD-1027, ORD-1030
Late count before the reorder: 13. The reorder reached 10. The printed schedule has 9 late orders.

Lowest capped score among the same README settings: defer, best_throughput, late 13, score 3799.13.
Each late order scores weight × (1 h + min(late hours, 24 h) + 0.05 × hours past 24). Density 0.40 is not eligible.
Powder machines are carrying about one and a half weeks more work than this week holds. On the chart, SLS-1, SLS-2, and MJF-1 run on time through Friday morning and are late after that.
fill_% on a powder build is bounding-box volume / (build height × bed area). The README 35% is that number when a build holds two or more parts. A platform build's fill_% is footprint area / platform area.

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

Late orders on the printed schedule:
- ORD-1005 High 162.3 h, packed 2027-01-15 11:46, print
- ORD-1031 Rush 19.7 h, packed 2027-01-12 13:11, print
- ORD-1018 Normal 189.9 h, packed 2027-01-21 15:24, print
- ORD-1012 Normal 64.0 h, packed 2027-01-16 09:28, print
- ORD-1019 Normal 141.9 h, packed 2027-01-20 15:22, print
- ORD-1028 Normal 18.4 h, packed 2027-01-15 11:54, print
- ORD-1037 Normal 135.8 h, packed 2027-01-21 09:21, print
- ORD-1017 Normal 86.7 h, packed 2027-01-19 08:13, print
- ORD-1040 Normal 21.7 h, packed 2027-01-16 15:10, print
