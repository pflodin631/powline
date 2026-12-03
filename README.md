# powline

Weekend backcountry snowboard trip planning for the Colorado Front Range (Berthoud, Loveland, Jones Pass,
Brainard Lake, Hidden Valley, Cameron Pass). Pulls CAIC danger ratings, SNOTEL snowpack and Open-Meteo
ridge-top weather, scores the zones, and writes a briefing + GPX.

**It is a planning aid, not an avalanche forecast.** Always read the full CAIC forecast, and verify the seed
coordinates, slope bands and elevations in `src/powline/zones.py` on CalTopo/Garmin Explore before relying on them.

## Setup

```sh
uv sync
cp .env.example .env   # optional, see below
uv run powline --help
```

`.env` (all optional):

```
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
EMERGENCY_CONTACT_NAME=
EMERGENCY_CONTACT_PHONE=
VEHICLE_INFO=Green Subaru Outback CO ABC123
```

## Commands

| Command | What it does |
| --- | --- |
| `powline sync` | Fetch CAIC polygons, SNOTEL, Open-Meteo into `data/powline.duckdb` |
| `powline rank --day saturday` | Rich table ranking all zones |
| `powline plan <zone> --date YYYY-MM-DD --partner "Name"` | Writes `output/<date>-<zone>.md` and `.gpx` |
| `powline notify --day saturday` | Telegram briefing (skipped if token/chat id unset) |
| `powline log <zone> --date YYYY-MM-DD` | Post-tour log to DuckDB + appended to the note |

Zone slugs: `berthoud-pass loveland-pass jones-pass brainard-lake hidden-valley cameron-pass`.

## How it decides

- CAIC zones are never hardcoded: each zone's trailhead is matched by point-in-polygon against the polygons
  CAIC is publishing now.
- Score (0-100): new snow 35, SWE 10, wind loading onto the zone's aspects 15, cold snow 15, fall-line/flat-exit 25,
  minus a penalty at CAIC >= 3.
- Hard overrides: CAIC >= 3 **or no CAIC rating** suppresses the steep Plan A and recommends the <30° Plan B.
  Ridge wind (80 m) > 25 mph during or within 6 h after snowfall raises a wind-slab flag; if every Plan A aspect
  is then wind-loaded, Plan A is suppressed too.
- The AWDB station endpoint ignores its `stateCode`/`networkCode` filters, so powline filters CO/SNTL itself.
  The nearest active station above 9,000 ft within 40 km is cached per zone on first sync.

## Weekly cron (Thursday 18:00 Mountain)

```cron
CRON_TZ=America/Denver
0 18 * * 4  cd /path/to/powline && /usr/bin/env uv run powline sync && uv run powline notify --day saturday
```

## Development

```sh
uv run ruff check . && uv run mypy --strict src && uv run pytest
```

Tests are offline (`respx`); `tests/fixtures/` holds responses recorded from the live APIs on 2026-12-03
(CAIC trimmed to CAIC features, stations trimmed to the Front Range).
