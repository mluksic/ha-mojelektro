# Entities

Each usage point becomes one device, *Moj elektro 3-123456*, with these
sensors. Entity IDs start with `sensor.moj_elektro_3_123456_`.

## Agreed power and time blocks

| Sensor | Value | Attributes |
|---|---|---|
| Agreed power block 1–5 | Agreed power (dogovorjena moč) for each time block, valid today, kW | |
| Current time block | Network-tariff block that applies now, 1–5 | `season` (high/low), `day_type` (workday/work_free), `schedule_today` (list of `start`, `end`, `block`) |
| Next time block change | When the block changes next | `next_block` |
| Current agreed power | Agreed power of the current block, kW, e.g. to keep a car charger below it | `agreed_power_by_block` |

The time block sensors are computed from the official schedule built into the
integration and update on the hour. They keep working when the Moj elektro API
is down. See [Time blocks and agreed power](tariffs.md).

## The last day

| Sensor | Value | Attributes |
|---|---|---|
| Last day energy import | Energy taken from the grid on the last complete day, kWh | `date`, `estimated_intervals` |
| Last day energy export | Energy returned to the grid that day (solar), kWh | `date`, `estimated_intervals` |
| Last day peak power | Highest 15-minute average power that day, kW | `date`, `interval_start` |
| Data available until | End of the newest reading (diagnostic) | |

Moj elektro publishes a day's readings the next morning, so "last day" is
usually yesterday.

## This month

| Sensor | Value | Attributes |
|---|---|---|
| Peak power this month block 1–5 | Highest 15-minute power in the block, kW | `month`, `interval_start`, `agreed_power`, `overshoot_intervals`, `max_overshoot` |
| Excess power this month block 1–5 | Excess power (presežna moč) of the block, kW | `month`, `overshoot_intervals` |
| Overshoots this month | 15-minute intervals above agreed power, all blocks | `month`, `blocks` |

"This month" is the month of the newest complete day, so on the 1st these
sensors still show the previous month until that day's data arrives. Blocks
that don't occur in the month (e.g. block 5 in the high season) are
`unknown`.

`blocks` on *Overshoots this month* lists, per block, the number of intervals,
the overshoots, the excess power and the five highest peaks, in the same shape
as the [Get peaks](actions.md#get-peaks) action. The peaks card reads it. It
is not stored in the history database.

## Statistics

Besides the sensors, the integration writes long-term statistics that the
Energy dashboard and statistics graph cards use:

| Statistic | What |
|---|---|
| *Moj elektro 3-123456 energy import* | Hourly energy taken from the grid, kWh |
| *Moj elektro 3-123456 energy export* | Hourly energy returned to the grid, kWh |
| *Moj elektro 3-123456 power* | Hourly mean, min and max of the four 15-minute powers, kW |

To see your peaks over time, add a **Statistics graph** card with
*Moj elektro … power* and the *max* stat.

The energy sensors deliberately have no `state_class`, so Home Assistant does
not build a second, wrongly-timed statistic from them; see
[How it works](how-it-works.md).
