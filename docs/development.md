# Development

## Setup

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

## Code layout

| File | What |
|---|---|
| `api.py` | Moj elektro API client, no Home Assistant imports |
| `coordinator.py` | Hourly polling and the statistics import |
| `energy.py` | Pure functions: hourly totals, peaks, month summaries |
| `tariff.py` | Time block schedules and holidays |
| `sensor.py` | Sensor entities |
| `services.py`, `services.yaml` | The `get_peaks` and `get_readings` actions |
| `websocket.py` | The schedule command the time blocks card uses |
| `card/` | The dashboard cards (plain JavaScript, no build step) |

## Screenshots

The images in `docs/images` are taken from `docs/screenshots/demo.html`,
which runs the real card code with made-up data. After changing a card,
regenerate them:

```bash
scripts/screenshots
```

It runs a headless browser (Playwright) in Docker.

## Releasing

1. Bump `version` in `custom_components/mojelektro_energy/manifest.json` and
   commit.
2. Tag and push: `git tag -a v<version> -m "v<version>" && git push origin v<version>`.
3. The release workflow checks that the tag matches the manifest and publishes
   the GitHub release. Home Assistant users then see the update.
