# Moj elektro Energy for Home Assistant

[![Release](https://img.shields.io/github/v/release/mluksic/ha-mojelektro)](https://github.com/mluksic/ha-mojelektro/releases)
[![Validate](https://github.com/mluksic/ha-mojelektro/actions/workflows/validate.yml/badge.svg)](https://github.com/mluksic/ha-mojelektro/actions/workflows/validate.yml)
![Home Assistant 2026.10+](https://img.shields.io/badge/Home%20Assistant-2026.10%2B-41BDF5)

Bring your smart meter data from [Moj elektro](https://mojelektro.si) into
Home Assistant: your real consumption in the Energy dashboard, the
network-tariff time blocks, and the moments you went above your agreed power.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/mluksic/ha-mojelektro/main/docs/images/cards-dark.png">
  <img alt="The time blocks card and the peaks card in Home Assistant" src="https://raw.githubusercontent.com/mluksic/ha-mojelektro/main/docs/images/cards-light.png" width="840">
</picture>

## What you get

- **Your real consumption in the Energy dashboard.** The 15-minute readings
  from your meter, on the hours you used the energy, with a year of history
  from day one. Solar export too.
- **Time blocks at a glance.** Which of the five network-tariff blocks applies
  now, when it changes, and your agreed power for it. The new 2027 schedule is
  built in.
- **Your peaks, month by month.** When you went above your agreed power, by
  how much, and what was switched on in your home at that moment.
- **Answers from your AI assistant.** Ask *"When did I go over my agreed power
  last month?"*: actions give assistants and scripts the data of any period
  in the last two years.
- **Private.** Everything runs in your Home Assistant. Your token goes only to
  the official Moj elektro API.

Available in English and Slovenian.

## Install

[![Open your Home Assistant instance and open this repository.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mluksic&repository=ha-mojelektro&category=integration)

Select **Install** and restart Home Assistant.

<details>
<summary>Other ways to install</summary>

- **Marketplace** (Home Assistant 2026.11 or newer): **Settings → Marketplace
  → Add from link**, enter `https://github.com/mluksic/ha-mojelektro`, then
  **Install**.
- **HACS** (Home Assistant 2026.10): menu → **Custom repositories**, add
  `https://github.com/mluksic/ha-mojelektro` as an **Integration**, then
  download **Moj elektro Energy**.
- **Manually**: copy `custom_components/mojelektro_energy` into the
  `custom_components` folder of your configuration.

Restart Home Assistant afterwards.
</details>

## Set up

1. On [mojelektro.si](https://mojelektro.si), go to **My profile** and create
   an API token with unlimited validity.
2. Note your usage point ID (EIMM), e.g. `3-123456`, under **Usage points /
   metering points**.
3. Add the integration and enter both:

   [![Open your Home Assistant instance and start setting up Moj elektro Energy.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mojelektro_energy)

Then put the data where you want it:

- **Energy dashboard**: **Settings → Dashboards → Energy → Add consumption**,
  choose *Moj elektro 3-123456 energy import*. With solar, add *energy export*
  under return to grid.
- **Cards**: edit a dashboard, **Add card**, search for **Moj elektro**.

## Examples

### Find out what caused a peak

Open the peaks card, pick a month and tap a peak. You see that day in
15-minute steps against your agreed power. **What happened then** opens the
logbook around that moment, with everything that was switched on or off.

### Run the water heater in cheaper blocks

```yaml
alias: Water heater outside blocks 1 and 2
triggers:
  - trigger: state
    entity_id: sensor.moj_elektro_3_123456_current_time_block
actions:
  - action: >-
      {{ 'switch.turn_off' if trigger.to_state.state in ['1', '2']
         else 'switch.turn_on' }}
    target:
      entity_id: switch.water_heater
```

### Ask your AI assistant

> **You:** When did I go over my agreed power in November, and what was on
> at the time?
>
> **Assistant:** Four times, all in block 1. The highest was Tuesday
> 17 November at 18:15: 4.62 kW against 3.5 kW agreed. The oven and the
> dishwasher were both on then.

The assistant calls the integration's *Get peaks* action and looks up your
other devices in Home Assistant's history. What it can tell depends on the
devices Home Assistant knows about. Setup:
[Actions and AI assistants](docs/actions.md).

## How it works

Every morning, Moj elektro publishes yesterday's 15-minute readings from your
meter. The integration checks for new data every hour, then:

1. adds the consumption to the hours you used it, so the Energy dashboard
   shows the right days;
2. puts every 15 minutes into its time block and compares it with your agreed
   power;
3. updates the sensors and the cards.

The time blocks come from the official schedule built into the integration,
so they also work when Moj elektro is down.

**Good to know:** the data is a day behind; Moj elektro has no live data. For
live power, add a P1 meter reader and show it on the time blocks card.

## Documentation

- [Entities](docs/entities.md): every sensor, attribute and statistic
- [Dashboard cards](docs/cards.md): what the cards show and their options
- [Actions and AI assistants](docs/actions.md): data for any period
- [Time blocks and agreed power](docs/tariffs.md): the terms explained
- [How it works](docs/how-it-works.md): the technical details
- [Development](docs/development.md): dev setup, tests, screenshots, releases

## License

MIT
