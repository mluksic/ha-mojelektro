# Time blocks and agreed power

Since 2024, the network charge in Slovenia depends on *when* you use
electricity and on the *agreed power* you reserve for each time of day. This
page explains the terms the integration uses.

## Time blocks

The day is split into five time blocks. Block 1 is the most expensive, block 5
the cheapest. Which block applies depends on:

- the **season**: high from November to February, low from March to October;
- the **day**: a working day, or a work-free day (Saturday, Sunday and
  work-free public holidays);
- the **hour**.

The integration has the official schedule built in, including public holidays
and Easter Monday, so the time block sensors work without the API.

**Changes on 1 January 2027** (Uradni list RS 76/25): on working days block 1
moves to 06–12 and 17–20, the low season no longer uses block 2, and
work-free days use only the two cheapest blocks of the season. Both schedules
are built in; the switch happens at midnight.

## Agreed power

For each block you have an agreed power (dogovorjena moč) in kW. You pay a
fixed monthly amount for it, more for the expensive blocks. The values must not
decrease from block 1 to block 5. The integration reads them from the API and
switches to next year's values at midnight on 1 January.

## Overshoots and excess power

Your meter measures the average power of every 15 minutes. When that average
is above the agreed power of its block, the interval is an **overshoot**.

For the overshoot charge, a block's overshoots in a month are combined into
one **excess power** (presežna moč) value: the square root of the sum of the
squared overshoots. One large overshoot therefore counts more than several
small ones.

Example: agreed power 6 kW and three intervals at 6.2, 6.3 and 6.3 kW give
√(0.2² + 0.3² + 0.3²) ≈ 0.47 kW of excess power.

The integration shows the kW values. The charge in euros also depends on the
block's tariff and on factors set by the energy agency (AGEN-RS), so check
your bill for the amounts.
