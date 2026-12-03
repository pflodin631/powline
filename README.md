# powline

Weekend backcountry snowboard trip planning for Colorado: 18 zones across the Front Range, Vail & Summit,
Sawatch, Aspen, Gunnison and the San Juans. By default only zones near your home location are used. Pulls CAIC danger ratings, SNOTEL snowpack and Open-Meteo
ridge-top weather, scores the zones, and writes a briefing + GPX.

**It is a planning aid, not an avalanche forecast.** Always read the full CAIC forecast, and verify the seed
coordinates, slope bands and elevations in `src/powline/zones.py` on CalTopo/Garmin Explore before relying on them.
Only `berthoud-pass` is marked `verified=True`; `powline plan` warns for every other zone.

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
HOME_LAT=39.7555        # default: Golden, CO
HOME_LON=-105.2211
MAX_RADIUS_MI=110       # zones whose trailhead is farther than this are skipped
DEFAULT_REGION=         # optional: front-range, vail-summit, sawatch, aspen, gunnison, san-juans
```

Zone selection for `sync`, `rank`, `notify` and `outlook`: `--all` (every zone) beats `--region <slug>`
(or `DEFAULT_REGION`), which beats the `MAX_RADIUS_MI` circle around `HOME_LAT`/`HOME_LON`.

## Commands

| Command | What it does |
| --- | --- |
| `powline sync [--region R \| --all]` | Fetch CAIC polygons, SNOTEL, Open-Meteo into `data/powline.duckdb` |
| `powline rank saturday [--region R \| --all]` | Rich table ranking the selected zones |
| `powline outlook [--region R \| --all]` | Live 10-day snow/gust totals (forecast only, no CAIC rating or scoring) |
| `powline plan <zone> --date YYYY-MM-DD --partner "Name"` | Writes `output/<date>-<zone>.md` and `.gpx` |
| `powline notify saturday [--region R \| --all]` | Telegram briefing (skipped if token/chat id unset) |
| `powline log <zone> --date YYYY-MM-DD` | Post-tour log to DuckDB + appended to the note |

Zone slugs by region:

- `front-range`: `berthoud-pass loveland-pass jones-pass butler-gulch brainard-lake hidden-valley cameron-pass`
- `vail-summit`: `vail-pass mayflower-gulch hoosier-pass`
- `sawatch`: `independence-pass-east monarch-pass`
- `aspen`: `mcclure-pass`
- `gunnison`: `kebler-pass washington-gulch`
- `san-juans`: `red-mountain-pass molas-pass wolf-creek-pass`

Each zone has its own `treeline_m` (3350 default, 3400 Sawatch/Gunnison, 3500 San Juans) for the Plan B band.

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

## Weekly timer (Thursday 18:00 Mountain, systemd user units)

`~/.config/systemd/user/powline.service`:

```ini
[Unit]
Description=powline Saturday briefing

[Service]
Type=oneshot
WorkingDirectory=%h/powline
ExecStart=/usr/bin/env uv run powline sync
ExecStart=/usr/bin/env uv run powline notify saturday
```

`~/.config/systemd/user/powline.timer`:

```ini
[Unit]
Description=powline weekly briefing

[Timer]
OnCalendar=Thu *-*-* 18:00:00 America/Denver
Persistent=true

[Install]
WantedBy=timers.target
```

```sh
systemctl --user daemon-reload && systemctl --user enable --now powline.timer
systemctl --user list-timers powline.timer
loginctl enable-linger "$USER"   # run even when logged out
```

## Development

```sh
uv run ruff check . && uv run mypy --strict src && uv run pytest
```

Tests are offline (`respx`); `tests/fixtures/` holds responses recorded from the live APIs on 2026-12-03
(CAIC trimmed to CAIC features, stations trimmed to the Front Range).
