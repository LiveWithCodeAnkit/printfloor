Solution: see README_RUN.md

# Coding Exercise: Print-Floor Scheduler

**Time:** up to 3 hours. **AI tools are fully allowed** (ChatGPT, Claude, Copilot, anything). **Any language.**

## The situation

You run the production floor of a 3D printing service bureau. It is **Monday 11 January 2027, 08:00**.

You have 6 machines (`machines.csv`) and 40 open orders (`orders.csv`). Your job is to **build the logic that plans production for this week**, starting with what runs today, and to explain your reasoning.

All data is fictional.

## Files

| File | What it has |
|---|---|
| `machines.csv` | Each machine: technology, build volume, the materials it supports, the material loaded now, its status at 08:00 Monday |
| `orders.csv` | Each order: part size (bounding box), volume, quantity, material, finish, which technologies are allowed, due date, priority |

## How the floor works

**Print time rules (simplified):**

| Technology | Print time | How parts share a build |
|---|---|---|
| SLA | 1.0 h + 0.08 h per mm of the tallest part | Parts sit flat on the build platform; any parts that fit on the platform together print in one build |
| DLP | 0.5 h + 0.02 h per mm of the tallest part | Same as SLA |
| SLS | 2 h warm-up + 0.10 h per mm of build height, then a cool-down **inside the machine** equal to the print time | Parts can be stacked in 3D inside the powder bed. Realistic packing is up to ~35% of the build volume (by bounding box) |
| MJF | 1.5 h + 0.07 h per mm of build height | Same packing as SLS. Cooling happens off-machine (see machine notes) |

**People and shifts:**
- Machines can run 24 hours, but **operators only start and unload builds between 08:00 and 20:00**.
- Post-processing team: **3 technicians, 08:00–17:00 with a 1-hour lunch**.

**Post-processing time:**

| Step | Time |
|---|---|
| Support removal (SLA/DLP) | 4 min per part |
| Depowdering (SLS/MJF) | 1 min per part |
| Bead-blast | +2 min per part |
| Dyed black | +60 min per dye batch (up to 200 parts per batch) |
| Sanded | +25 min per part |
| Sanded + painted | +70 min per part |
| QC and packing | 10 min per order |

**Dispatch:** the courier collects at **18:00** every working day (Mon–Sat). An order counts as on time if it is packed by **17:30 on its due date**.

## What to hand in

1. **A short write-up (1–2 pages):** your approach, the assumptions you made, the trade-offs you chose, and anything in the data that worried you.
2. **Questions:** a list of what you would ask the production manager or the customer before going live.
3. **A working prototype** that produces a schedule: which build goes on which machine, when, with which orders in it. Rough is fine; it must run.
4. **Your AI chat transcripts** (export or screenshots). We care about how you used AI, not whether you did.

## How we'll judge it

We are **not** grading syntax or code style. We are looking at how you think: how you break the problem down, what you notice, what you question, and how you handle trade-offs.

There is no single right answer. A simple plan with clear reasoning beats a clever one you can't explain.

After you submit, there will be a **30-minute call** where we walk through your solution and change the situation on you.
