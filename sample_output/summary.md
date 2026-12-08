# Week of 11 January 2027

Printed schedule: fewest late orders, defer, best_throughput, density 0.35, cool-down full.
On time: 28. Late: 11. Not scheduled (no machine for the material): ORD-1002.
Reorder: scheduling the 3 orders that are late by at most 24 h first cut the late count from 13 to 11.
Late count before that reorder: 13. After: 11.

Lowest capped score among the same README settings: defer, best_throughput, late 13, score 3791.97.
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
SLS       139.4    459.0    205.3    205.3     48.4     24.0    310.4      0.0    135.4      0.0
MJF        89.6    233.8    141.8      0.0     92.0      0.0     82.4      0.0     47.3      6.2
Actual exceeds the lower bound when the schedule also prints work that could have moved, a past-due order is still printed, a build is taller than its lowest face, or the machine waits for an operator. Cool-down is already inside the SLS lower bound, so it is not that gap. Idle does not explain it.

Late orders on the printed schedule:
- ORD-1005 High 161.3 h, packed 2027-01-15 10:46, print
- ORD-1031 Rush 115.7 h, packed 2027-01-16 13:11, print
- ORD-1022 Normal 17.7 h, packed 2027-01-13 11:14, print
- ORD-1018 Normal 134.8 h, packed 2027-01-19 08:18, print
- ORD-1021 Normal 111.7 h, packed 2027-01-18 09:10, print
- ORD-1010 Normal 111.5 h, packed 2027-01-18 09:00, print
- ORD-1012 Normal 64.0 h, packed 2027-01-16 09:28, print
- ORD-1019 Normal 141.9 h, packed 2027-01-20 15:22, print
- ORD-1027 Normal 140.7 h, packed 2027-01-20 14:10, print
- ORD-1006 Normal 134.7 h, packed 2027-01-20 08:11, print
- ORD-1037 Normal 159.8 h, packed 2027-01-22 09:21, print
