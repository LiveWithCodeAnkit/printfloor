# Questions

Draft. Twelve questions, the ones that move the plan. Rewrite them in your own words.

1. **How many operators start and unload machines, and how long is each visit?** The printed plan allows overlapping visits. One operator and 20 minutes per visit raises the late count from 13 to 16 on the same rules. `--operators 1 --handling-minutes 20`.

2. **What is cooling in SLS-1 at 08:00 Monday?** It is not one of the 40 orders. We free the machine at 09:00. A longer cool-down moves Monday.

3. **Can we send ORD-1017 out?** It fits only SLS-1, holds it for about 91 hours, and is now 86.7 hours late. Without it, 7 orders are late instead of 9. ORD-1028 and ORD-1040 finish on time. ORD-1015 becomes late.

4. **Can ORD-1031 run anywhere but SLS, or can it slip?** It is due Monday and packed Tuesday 12 January, 19.7 hours late. It still cannot finish on Monday. Removing it leaves 10 late, not fewer: three orders are saved and five become late. The score falls because a weight-100 order leaves the sum.

5. **Does 35% apply to both SLS and MJF, and is the volume the bounding box or the solid?** We use 0.35 on both, and only when a build holds two or more parts. One part keeps its geometric height. Density 0.40 is 19 late and is not the plan.

6. **What do we do with ORD-1002 (Castable Wax)?** No machine lists it. It is not scheduled and it is not in the late count.

7. **Will the customer accept the substitutions for ORD-1008 and ORD-1029?** They are recorded and turned off. A yes changes the material.

8. **Is Sunday closed?** The powder machines are late from Friday morning on. A Sunday window takes part of that backlog. The printed plan does not start or unload on Sunday.

9. **Can an order ship before the last part is packed?** We pack the order when the quantity is ready. A partial shipment would let a late order send what is already done.

10. **Does a material clean on SLS-2 affect the PA12 warranty?** SLS-2 is the only home for PA11 and TPU. A clean is 8 hours. If PA12 cannot follow that clean, the shared work cannot move.

11. **Are ORD-1009 and ORD-1035 one order entered twice?** Both are kept.

12. **ORD-1005 was already due on 8 January.** What was promised, and is a pack on 15 January still acceptable?
