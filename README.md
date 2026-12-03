# Moj elektro Energy for Home Assistant

Brings your electricity data from [Moj elektro](https://mojelektro.si), the
portal of the Slovenian distribution network operators, into Home Assistant:

- **Energy dashboard** with correct hourly consumption and export, including
  up to a year of history on first setup.
- **Agreed power** (dogovorjena moč) for each of the five network-tariff time
  blocks, as valid today.
- **Last day** consumption, export and peak 15-minute power.
- **Current time block** (1–5), when it changes next, and the agreed power
  that applies right now.
- **Peaks and overshoots** of agreed power per time block for the month, the
  basis of the overshoot charge.
- **Actions** that return the peaks or the 15-minute readings of any period,
  for scripts and AI assistants.

Everything runs locally in your Home Assistant. Your API token is sent only to
the official Moj elektro API (`api.informatika.si`).

## How it works

```
Moj elektro API ──(hourly poll)──► coordinator ──► sensors (agreed power, last day)
   15-min readings, a day late        │
                                      └──► hourly long-term statistics
                                           written at the hour the energy was used
                                           ──► Energy dashboard
```

Moj elektro publishes the previous day's 15-minute readings each morning. A
normal sensor would record that energy at the time it was fetched, i.e. on the
wrong day. This integration instead writes **external statistics** with the
real timestamps, the same approach Home Assistant's built-in Opower
integration uses.

Readings marked as estimated are replaced by the operator later, so every
update re-reads the last seven days and overwrites those hours.

## Installation

[![Open your Home Assistant instance and open this repository.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mluksic&repository=ha-mojelektro&category=integration)

The button opens the repository in your Home Assistant (the Marketplace on
2026.11 or newer, HACS on older versions). Select **Install** there. Or do it
by hand:

### Marketplace (Home Assistant 2026.11 or newer, recommended)

1. Go to **Settings → Marketplace**, select **Add from link** and enter
   `https://github.com/mluksic/ha-mojelektro`.
2. Open the repository, select **Install**, and restart Home Assistant if
   asked.

### HACS (Home Assistant 2026.10)

1. In HACS, open the menu → **Custom repositories**, add
   `https://github.com/mluksic/ha-mojelektro` with type **Integration**.
2. Download **Moj elektro Energy** and restart Home Assistant.

### Manual

Copy `custom_components/mojelektro_energy` into the `custom_components` folder
of your Home Assistant configuration and restart.

## Configuration

1. On [mojelektro.si](https://mojelektro.si) go to **My profile** and create an
   API token with unlimited validity.
2. Note your usage point ID (EIMM), e.g. `3-123456`, from
   **Usage points / metering points**.
3. In Home Assistant: **Settings → Devices & services → Add integration →
   Moj elektro Energy**, and enter both. Or use this button:

   [![Open your Home Assistant instance and start setting up Moj elektro Energy.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mojelektro_energy)

To add the data to the Energy dashboard: **Settings → Dashboards → Energy →
Add consumption**, pick *Moj elektro 3-123456 energy import*. If you have
solar, add *energy export* under return to grid.

## Entities

| Entity | Description |
|---|---|
| Agreed power block 1–5 | Agreed power for each time block, valid today (kW) |
| Last day energy import / export | Total for the last complete day (kWh); attribute `date` |
| Last day peak power | Highest 15-minute average power that day (kW) |
| Data available until | End of the newest reading (diagnostic) |
| Current time block | Network tariff block 1–5 now; attributes `season`, `day_type`, `schedule_today` |
| Next time block change | When the block changes next; attribute `next_block` |
| Current agreed power | Agreed power of the current block (kW), e.g. to limit charging below it |
| Peak power this month block 1–5 | Highest 15-minute power in the block this month; attributes `agreed_power`, `overshoot_intervals`, `max_overshoot`, `interval_start` |
| Excess power this month block 1–5 | Excess power (presežna moč) in the block this month (kW), see below |
| Overshoots this month | Number of 15-minute intervals above agreed power, all blocks |

"This month" is the month of the newest complete day, so on the 1st these
sensors still show the previous month until that day's data arrives.

The integration also writes hourly **power** statistics (mean, min and max
of the four 15-minute values). Add a *Statistics graph* card with
*Moj elektro … power* and the *max* stat to see your peaks over time.

The energy sensors deliberately have no `state_class`, so Home Assistant does
not build a second, wrongly-timed statistic from them. Use the external
statistics for the Energy dashboard.

## Actions

The sensors show the last day and the current month. Two actions return data
for any period of the last two years. They read from the Moj elektro API on
each call and change nothing. Try them in **Developer tools → Actions**.

**Get peaks** (`mojelektro_energy.get_peaks`): the highest 15-minute import
powers in each time block, when they happened and how far they were above
agreed power. Up to 366 days per call; without dates it covers the month of
the latest data.

```yaml
action: mojelektro_energy.get_peaks
data:
  start_date: "2026-11-01"
  end_date: "2026-11-30"
  limit: 3   # peaks per block, default 5
  block: 1   # optional, one block only
```

```yaml
usage_point: 3-123456
start_date: "2026-11-01"
end_date: "2026-11-30"
data_until: "2026-12-01T00:00:00+01:00"
blocks:
  - block: 1
    intervals: 924            # 15-minute intervals in block 1 that month
    overshoot_intervals: 2
    peaks:
      - start: "2026-11-12T18:15:00+01:00"
        block: 1
        power_kw: 4.2
        agreed_power_kw: 3.5
        over_kw: 0.7
        estimated: false
      # ...
```

**Get readings** (`mojelektro_energy.get_readings`): every 15-minute interval
of up to 7 days, with its time block, import and export power, and the agreed
power. Shows the shape of a peak, e.g. a short spike or a long plateau.
Without dates it returns the latest complete day.

```yaml
action: mojelektro_energy.get_readings
data:
  start_date: "2026-11-12"
  end_date: "2026-11-12"   # optional, defaults to start_date
```

Times are Slovenian time. Power is the 15-minute average in kW; the energy of
an interval in kWh is power / 4. With more than one usage point, choose it
with `config_entry_id`. In a script, store the result with
`response_variable`.

## Use with an AI assistant

The integration provides the facts; an AI assistant connected to Home
Assistant can answer questions with them, e.g. *"When did I go over my agreed
power in November, and what was running at the time?"*

- **MCP clients that can call Home Assistant actions** can use both actions
  directly and compare the peak times with the history of your other
  devices.
- **Assist with an LLM** cannot call any action, only exposed entities and
  scripts. Expose the Moj elektro sensors under **Settings → Voice assistants
  → Expose**, and wrap the action in a script that returns its response:

```yaml
moj_elektro_peaks:
  alias: Moj elektro peaks
  description: >-
    Highest 15-minute electricity peaks per network tariff time block, with
    time, power, agreed power and how far it was exceeded.
  fields:
    start_date:
      description: First day, YYYY-MM-DD
      required: true
      selector:
        date:
    end_date:
      description: Last day, YYYY-MM-DD
      required: true
      selector:
        date:
  sequence:
    - action: mojelektro_energy.get_peaks
      data:
        start_date: "{{ start_date }}"
        end_date: "{{ end_date }}"
      response_variable: peaks
    - stop: Peaks found
      response_variable: peaks
```

Then expose the script to Assist as well.

## Overshoots

When a 15-minute average goes above the agreed power of its block, that
interval is an overshoot. For the overshoot charge, the overshoots of a
block in a month are combined into one **excess power** value: the square
root of the sum of the squared overshoots. One large overshoot therefore
counts more than several small ones. Example: agreed power 6 kW and
overshoots to 6.2, 6.3 and 6.3 kW give √(0.2² + 0.3² + 0.3²) ≈ 0.47 kW.
The integration shows the kW values; the charge in euros also depends on
the block's tariff and factors set by the energy agency.

## Time blocks

Network charges use five time blocks that depend on the season (high:
November–February, low: March–October), on the day (working day, or
Saturday, Sunday and work-free holidays) and on the hour. The time block
sensors are computed locally from the official schedule, so they keep
working when the API is down. The schedule changes on 1 January 2027
(Uradni list RS 76/25): block 1 moves to 06–12 and 17–20 on working days,
and the low season no longer uses block 2. Both schedules are built in.

## Dashboard cards

The integration includes two cards; no separate install is needed. Edit a
dashboard, select **Add card** and search for **Moj elektro**. The cards show
facts only; they don't give advice.

**Moj elektro time blocks**: when electricity is expensive.

- The current block, when it changes, and the agreed power that applies now.
- Optional live power (e.g. from a P1 meter reader) against that agreed
  power.
- Today's blocks as a 24-hour bar. Tap or hover a block for its hours and
  agreed power; use ‹ › to look at other days, e.g. how 1 January 2027 changes.
- A week overview; tap a day to open it.

```yaml
type: custom:mojelektro-time-block-card
entity: sensor.moj_elektro_3_123456_current_time_block
power_entity: sensor.p1_meter_power  # optional
```

**Moj elektro peaks**: when you went above your agreed power.

- How many 15-minute intervals were above agreed power in the month, and per
  block the highest peaks with their date, time and how far above they were.
- ‹ › switches months, back to the oldest data Moj elektro keeps (2 years).
  The latest month comes from the sensors; older months are loaded with the
  *Get peaks* action when you open them.
- Tap a peak to see that whole day in 15-minute steps against the agreed
  power, and open the logbook around that time to see what was switched on.

```yaml
type: custom:mojelektro-peaks-card
entity: sensor.moj_elektro_3_123456_overshoots_this_month
peaks: 3  # optional, peaks per block (1-5)
```

## Limitations

- No real-time data: the API delivers the previous day, usually by 06:00–11:00.
  For live power, read the meter's P1 port with a separate device.
- The API returns at most 35 days per request and 2 years of history.

## Development

The easiest way is the dev container (VS Code + Docker):

1. Open the folder in VS Code and choose **Reopen in Container**.
2. Run `scripts/develop`, then open http://localhost:8123. This development
   instance is separate from your real Home Assistant.
3. Run tests with `scripts/test` (extra arguments go to pytest), format and
   fix lint with `scripts/lint`.

Without the dev container, `scripts/test` runs the tests in Docker (image
built from `Dockerfile.dev`), so you don't need Python 3.14 installed locally.
The same image runs a development Home Assistant:

```bash
docker build -f Dockerfile.dev -t ha-mojelektro-env .
docker run --rm -it -p 127.0.0.1:8123:8123 -v "$PWD:/repo" ha-mojelektro-env scripts/develop
```

In PyCharm, add the `ha-mojelektro-env` image as a Docker interpreter
(Settings → Python Interpreter → Add Interpreter → On Docker).

Test fixtures in `tests/fixtures` are real API responses with personal data
replaced and consumption values made synthetic.

## Releasing

1. Bump `version` in `custom_components/mojelektro_energy/manifest.json` and
   commit.
2. Tag and push: `git tag -a v<version> -m "v<version>" && git push origin v<version>`.
3. The release workflow checks that the tag matches the manifest and publishes
   the GitHub release. HACS users then see the update.

## License

MIT
