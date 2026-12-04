# powline

Weekend backcountry snowboard trip planning for Colorado: 18 zones across the Front Range, Vail & Summit,
Sawatch, Aspen, Gunnison and the San Juans. By default only zones within `MAX_RADIUS_MI` of your home location
are used. Pulls CAIC danger ratings, SNOTEL snowpack and Open-Meteo ridge-top weather, scores the zones, and writes
a briefing + GPX.

**It is a planning aid, not an avalanche forecast.** Always read the full CAIC forecast, and verify the seed
coordinates, slope bands and elevations in `src/powline/zones.py` on CalTopo/Garmin Explore before relying on them.
The 7 Front Range zones are `verified=True` (Plan A/Plan B checked on CalTopo); `powline plan` warns for every other zone.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you).

```sh
uv sync                                  # install
cp .env.example .env                     # optional: Telegram, home location, region
uv run powline rank                      # rank zones for the coming Saturday
uv run powline rank sunday -r front-range
uv run powline plan berthoud-pass        # write .md + .gpx to output/ for the coming Saturday
uv run powline plan berthoud-pass --date 2026-12-12 --partner "Sam"
```

The day is optional and defaults to `saturday`. `rank`, `notify` and `plan` fetch fresh data on their own when the
cache is missing or older than 12 h, so you rarely need `powline sync` by hand (use it in a timer, or to refresh
early). If the fetch fails they fall back to cached data and flag it as stale.

Settings live in `.env` (all optional):

```
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
EMERGENCY_CONTACT_NAME=
EMERGENCY_CONTACT_PHONE=
VEHICLE_INFO=Green Subaru Outback CO ABC123   # example; goes in the check-in text
HOME_LAT=39.7555        # default: Golden, CO
HOME_LON=-105.2211
MAX_RADIUS_MI=110       # zones whose Plan A is farther than this are skipped
DEFAULT_REGION=         # optional: front-range, vail-summit, sawatch, aspen, gunnison, san-juans
DB_PATH=data/powline.duckdb
OUTPUT_DIR=output
```

Zone selection for `sync`, `rank`, `notify` and `outlook`: `--all` (every zone) beats `--region <slug>` / `-r`
(or `DEFAULT_REGION`), which beats the `MAX_RADIUS_MI` circle around `HOME_LAT`/`HOME_LON`.

## Commands

| Command | What it does |
| --- | --- |
| `powline sync [-r R \| --all]` | Fetch CAIC polygons, SNOTEL, Open-Meteo into `data/powline.duckdb` |
| `powline rank [day] [-r R \| --all]` | Rich table ranking the selected zones |
| `powline outlook [-r R \| --all]` | Live 10-day snow/gust totals (forecast only, no CAIC rating or scoring) |
| `powline plan <zone> [--date YYYY-MM-DD] [--partner "Name"]` | Writes `output/<date>-<zone>.md` (briefing + check-in text) and `.gpx` |
| `powline notify [day] [-r R \| --all]` | Telegram briefing (skipped if token/chat id unset) |
| `powline log <zone> --date YYYY-MM-DD` | Post-tour log (asks four questions) to DuckDB + appended to the note |

### Interpreting `rank` output

- **Score bands:** `75+` is a prime storm cycle, `55–74` a solid tour, `<50` low-tide or wind-scoured. The practical
  ceiling is ~85–90, because major storms usually trigger `CAIC 3` penalties.
- **`72h SWE / depth`** is trailing SNOTEL ground truth (negative depth = settling). `Ridge wind` and `Plan` apply to
  the target tour day.
- **`SLAB`** means ridge winds `>25 mph` in an hour with snowfall (≥0.02 in) in that hour or the 6 h before, even if tour-day wind is lighter.
  **`Safe aspect / band (ft)`** lists the non-wind-loaded aspects and elevation range for the recommended plan.

Zone slugs by region:

- `front-range`: `berthoud-pass loveland-pass jones-pass butler-gulch brainard-lake hidden-valley cameron-pass`
- `vail-summit`: `vail-pass mayflower-gulch hoosier-pass`
- `sawatch`: `independence-pass-east monarch-pass`
- `aspen`: `mcclure-pass`
- `gunnison`: `kebler-pass washington-gulch`
- `san-juans`: `red-mountain-pass molas-pass wolf-creek-pass`

Each zone has its own `treeline_m` for the Plan B band: 3350 m default (Front Range, Aspen), 3480 Mayflower Gulch,
3400 Sawatch/Gunnison, 3500 San Juans.

## How it decides

- CAIC zones are never hardcoded: each zone's Plan A point is matched by point-in-polygon against the polygons
  CAIC is publishing now.
- Score (0-100): new snow 35, SWE 10, wind loading onto the zone's aspects 15, cold snow 15, fall-line/flat-exit 25,
  minus a penalty when Plan A is suppressed (halved if Plan B is sheltered trees).
- Hard overrides: CAIC 3 **or no/expired CAIC rating** suppresses the steep Plan A and recommends the <30° Plan B.
  CAIC 4-5 gives **NO TOUR**. Ridge wind (80 m) > 25 mph during or within 6 h after snowfall raises a wind-slab
  flag; if every Plan A aspect is then wind-loaded, Plan A is suppressed too.
- Stale data is flagged, not hidden: forecast cache older than 12 h, SNOTEL older than 48 h, expired CAIC rating.
- The nearest station above 9,000 ft within 40 km is cached per zone on first sync.

## Weekly timer (Thursday 18:00 Mountain, systemd user units)

`~/.config/systemd/user/powline.service`:

```ini
[Unit]
Description=powline Saturday briefing

[Service]
Type=oneshot
WorkingDirectory=%h/powline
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
