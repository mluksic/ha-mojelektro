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

The energy sensors deliberately have no `state_class`, so Home Assistant does
not build a second, wrongly-timed statistic from them. Use the external
statistics for the Energy dashboard.

## Time blocks

Network charges use five time blocks that depend on the season (high:
November–February, low: March–October), on the day (working day, or
Saturday, Sunday and work-free holidays) and on the hour. The time block
sensors are computed locally from the official schedule, so they keep
working when the API is down. The schedule changes on 1 January 2027
(Uradni list RS 76/25): block 1 moves to 06–12 and 17–20 on working days,
and the low season no longer uses block 2. Both schedules are built in.

### Dashboard card

The integration includes a card for the time blocks. No separate install is
needed: edit a dashboard, select **Add card** and search for **Moj elektro
time blocks**.

- The current block, when it changes, and the agreed power that applies now.
- Today's blocks as a 24-hour bar. Tap or hover a block for its hours and
  agreed power; use ‹ › to look at other days, e.g. how 1 January 2027 changes.
- A week overview; tap a day to open it.
- Optional live power (e.g. from a P1 meter reader) against the current
  agreed power, turning orange from 80 % and red above it.
- Tap the block, a value or a chip to open the sensor's history.

```yaml
type: custom:mojelektro-time-block-card
entity: sensor.moj_elektro_3_123456_current_time_block
power_entity: sensor.p1_meter_power  # optional
title: Time blocks                   # optional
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
