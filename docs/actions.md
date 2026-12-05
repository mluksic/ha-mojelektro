# Actions and AI assistants

The sensors show the last day and the current month. Two actions return data
for any period of the last two years. They read from the Moj elektro API on
each call and change nothing. Try them in **Developer tools → Actions**.

## Get peaks

`mojelektro_energy.get_peaks` returns the highest 15-minute import powers in
each time block, when they happened and how far they were above agreed power.
Up to 366 days per call; without dates it covers the month of the latest data.

```yaml
action: mojelektro_energy.get_peaks
data:
  start_date: "2026-11-01"
  end_date: "2026-11-30"
  limit: 3   # peaks per block, default 5, at most 50
  block: 1   # optional, one block only
```

Response:

```yaml
usage_point: 3-123456
start_date: "2026-11-01"
end_date: "2026-11-30"
data_until: "2026-12-01T00:00:00+01:00"
blocks:
  - block: 1
    intervals: 924            # 15-minute intervals in block 1 that month
    overshoot_intervals: 4    # of which above agreed power
    peaks:
      - start: "2026-11-17T18:15:00+01:00"
        block: 1
        power_kw: 4.62
        agreed_power_kw: 3.5
        over_kw: 1.12
        estimated: false
      # ...
```

## Get readings

`mojelektro_energy.get_readings` returns every 15-minute interval of up to 7
days, with its time block, import and export power, and the agreed power. It
shows the shape of a peak, e.g. a short spike or a long plateau. Without dates
it returns the latest complete day.

```yaml
action: mojelektro_energy.get_readings
data:
  start_date: "2026-11-17"
  end_date: "2026-11-17"   # optional, defaults to start_date
```

Each reading has `start`, `block`, `power_kw`, `export_power_kw`,
`agreed_power_kw`, `over_kw` and `estimated`.

## Details

- Times are Slovenian time. Power is the 15-minute average in kW; the energy
  of an interval in kWh is power / 4.
- `data_until` says where the data stops; Moj elektro is about a day behind.
- `estimated` values may still be corrected by the network operator.
- With more than one usage point, choose it with `config_entry_id`.
- In a script, store the result with `response_variable`.

## Use with an AI assistant

The integration provides the facts; an AI assistant connected to Home
Assistant can answer questions with them, e.g. *"When did I go over my agreed
power in November, and what was running at the time?"*

- **MCP clients that can call Home Assistant actions** can use both actions
  directly and compare the peak times with the history of your other
  devices.
- **Assist with an LLM** can't call any action, only exposed entities and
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
