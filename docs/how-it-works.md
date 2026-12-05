# How it works

```
Moj elektro API ──(hourly poll)──► coordinator ──► sensors (agreed power, last day, month)
   15-min readings, a day late        │
                                      └──► hourly long-term statistics
                                           written at the hour the energy was used
                                           ──► Energy dashboard

clock + built-in tariff schedule ─────────► time block sensors (no API needed)

dashboard cards, scripts, AI assistants ──► actions ──► Moj elektro API (on request)
```

## Data source

[Moj elektro](https://mojelektro.si) is the portal of the Slovenian
distribution network operators. Its API
([documentation](https://docs.informatika.si/mojelektro/api/)) returns the
15-minute readings of your smart meter and your agreed power. The integration
calls it with your token; nothing else is contacted.

The API delivers the previous day, usually by 06:00–11:00. It returns at most
35 days per request and data up to 2 years old.

## Polling

The integration polls once an hour. Each poll:

1. refreshes the usage point and agreed power (at most every 12 hours);
2. reads the 15-minute readings from the last week, or from the first day of
   the current month if that is earlier;
3. writes the hourly statistics;
4. updates the sensors.

On first setup it imports a year of history. After Home Assistant was off for
a while, it continues from the last imported hour.

## Why external statistics

Moj elektro publishes the previous day's readings each morning. A normal
sensor would record that energy at the time it was fetched, i.e. on the wrong
day. This integration instead writes **external statistics** with the real
timestamps, the same approach Home Assistant's built-in Opower integration
uses. The energy sensors therefore have no `state_class`; otherwise Home
Assistant would build a second, wrongly-timed statistic from them.

Readings marked as estimated are replaced by the operator later, so every
update re-reads the last seven days and overwrites those hours. Writing the
same hour again replaces the old value, so this is safe to repeat.

## Time blocks

The time block sensors use the clock and the tariff schedule in
`tariff.py`, not the API, so they keep working when the API is down. They
update on the hour. The dashboard card asks the integration for other days
over Home Assistant's websocket, so the schedule exists only once, in Python.

## Actions

The `get_peaks` and `get_readings` actions read from the API on each call.
They are meant for occasional use: the peaks card calls them when you open an
older month or a day, scripts and AI assistants when they need a period the
sensors don't cover.

## Privacy

Everything runs in your Home Assistant. The API token is stored in Home
Assistant's config entry and sent only to `api.informatika.si`. There is no
cloud service in between.
