# Questions

Draft. Rewrite these in your own words before the call. Each one changes the plan or the promise, which is why it is here.

## Production manager

**What is in the SLS-1 build that is still cooling at 08:00 Monday?** The status line says a build is cooling and cannot be cancelled. It is not one of the 40 orders. We start SLS-1 at 09:00 and we do not know the material or the height of what is already in it. If that cool-down is longer than an hour, Monday morning moves.

**How many operators can start or unload at the same time?** The model only enforces the window, 08:00–20:00 Monday–Saturday. It does not cap the headcount. If the floor has one operator, every start and unload that currently overlaps has to queue, and the powder backlog gets worse.

**Can an order ship in parts?** We hold a build until the order's quantity is in one or more builds, and we pack the order when the last part is ready. A partial shipment would let a late order send what is already packed.

**Can painting and drying run in parallel, and is the 70-minute paint block one part at a time?** We treat paint as 70 minutes per part, atomic, on one technician. If a rack can hold several parts, the labour hours drop and a few SLA orders that are tight on the bench might move. On this plan the late orders are print-limited, so paint only matters if the print itself gets earlier.

**Is lunch 12:00–13:00 for all three technicians, and is Sunday closed?** We close the bench for that hour and we do not start or unload on Sunday. A Sunday operator window would absorb part of the powder spill. A shorter lunch would not: the late orders are waiting on the machines.

**Does the dye bath need a technician for the whole hour, or only to load and unload it?** We book 60 minutes per batch of up to 200 parts. If the hour is unattended, that technician can prep the next order.

**Does a PA12 change, or a clean, affect the warranty on SLS-2?** SLS-2 is the only machine for PA11 and TPU. A clean is 8 hours. If the customer will not accept PA12 after a TPU clean, or the other way around, those changeovers become hard walls and the PA12 that we currently share with MJF has to stay on one machine.

**Does the 35% rule apply to both SLS and MJF, and is it the bounding box or the real part volume?** We apply 0.35 to both powder beds, and only when a build holds two or more parts. One part keeps its geometric height. The volume is the bounding box, not the solid. A real packing density, or a gap other than 2 mm, changes how many parts sit in one build. Tilting an SLA part off the axis is not allowed; the part stands on a face.

**What is the gap we should leave between parts, and can an SLA part be tilted?** We use 2 mm and axis-aligned faces. A tilt that shortens the height is the fastest way to cut SLA print time, and the README does not allow it.

## Customer

**ORD-1031, Indus EV, the rush bracket.** It is due Monday 17:30. The shortest print that fits is 14 hours, and the machine is occupied for 28 hours from 09:00, so it cannot be on time on this floor. On the printed plan it is packed Saturday 16 January, about 116 hours late. Is SLS required, or can it run somewhere else? If it can slip, say so; if it cannot, it is an outsourcing question. Removing it from this floor drops the late count by one (itself). It does not pull the other late orders back onto their dates. The 28 hours it uses are on Saturday, after those orders have already missed.

**ORD-1017, the duct.** It is one part, 420 mm, and it fits only SLS-1. It is on time, and it holds that machine for about 88 hours. Taking it off this floor is the move that helps other orders. Confirm before promising that to the other customers.

**ORD-1005, Nimbus, already due 8 January.** What was promised, and is the 15 January pack still acceptable? It is in the plan. It was late before Monday.

**ORD-1002, Castable Wax.** No machine on this floor lists that material. The order is not scheduled and it is not in the late count. Is there a substitute, or does it leave the building?

**ORD-1008 and ORD-1029.** The overrides offer SLA / Standard Grey and DLP / Rigid White. We did not apply them. Both need a yes from the customer before the material changes.

**ORD-1009 and ORD-1035.** Same customer, same part description, both kept. Are they one order entered twice?

**ORD-1031's neighbours at Indus EV (ORD-1010, ORD-1027).** They are also late. One conversation can cover the rush and the two normal orders, but they miss for different reasons.
