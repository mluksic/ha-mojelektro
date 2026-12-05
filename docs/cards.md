# Dashboard cards

The integration includes two cards; no separate install is needed. Edit a
dashboard, select **Add card** and search for **Moj elektro**. Both can be
set up in the visual editor. The cards show facts only; they don't give
advice. They are in English or Slovenian, following your Home Assistant
language.

![Time blocks and peaks cards](images/cards-light.png)

## Time blocks

When electricity is expensive.

- The current block, when it changes, and the agreed power that applies now.
- Optional live power (e.g. from a P1 meter reader) against that agreed
  power, orange from 90 % and red above it.
- Today's blocks as a 24-hour bar. Tap or hover a block for its hours and
  agreed power; ‹ › shows other days, e.g. how 1 January 2027 changes.
- A week overview; tap a day to open it.
- Tap the block or a value to open the sensor and its history.

```yaml
type: custom:mojelektro-time-block-card
entity: sensor.moj_elektro_3_123456_current_time_block
power_entity: sensor.p1_meter_power   # optional
title: Time blocks                    # optional
```

| Option | Required | Description |
|---|---|---|
| `entity` | yes | The *Current time block* sensor; the card finds the other sensors of the same usage point |
| `power_entity` | no | A power sensor (W or kW) with your live consumption |
| `title` | no | Card title |

## Peaks

When you went above your agreed power.

- How many 15-minute intervals were above agreed power in the month, and per
  block the highest peaks with their date, time and how far above they were.
- ‹ › switches months, back to the oldest data Moj elektro keeps (2 years).
  The latest month comes from the sensors; older months are loaded with the
  [Get peaks](actions.md#get-peaks) action when you open them, once per page
  load.
- Tap a peak to see that whole day in 15-minute steps, colored by block, with
  the agreed power as a line. Hover or tap a bar for its values.
- **What happened then** opens the Home Assistant logbook from an hour before
  to an hour after the peak, to see what was switched on.

```yaml
type: custom:mojelektro-peaks-card
entity: sensor.moj_elektro_3_123456_overshoots_this_month
peaks: 3   # optional
```

| Option | Required | Description |
|---|---|---|
| `entity` | yes | The *Overshoots this month* sensor |
| `peaks` | no | Peaks shown per block, 1–5, default 3 |
| `title` | no | Card title |
