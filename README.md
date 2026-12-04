# powline

Weekend backcountry ski and snowboard trip planning for Colorado: 18 zones across the Front Range, Vail & Summit,
Sawatch, Aspen, Gunnison and the San Juans. Set a home location to only use zones within `MAX_RADIUS_MI` of it;
without one every zone is used. Pulls CAIC danger ratings, SNOTEL snowpack and Open-Meteo ridge-top weather, scores
the zones, and writes a briefing + GPX.

**It is a planning aid, not an avalanche forecast.** Always read the full CAIC forecast, and check the
lines in `src/powline/zones.py` on CalTopo/Garmin Explore before relying on them. All 22 zones are `verified=True`
(Plan A/Plan B pins audited on CalTopo, elevations from USGS EPQS); slope bands are still approximate.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you).

```sh
uv sync                                  # install
cp .env.example .env                     # optional: Telegram, home location, region
uv run powline rank                      # rank zones for the coming weekend (Saturday + Sunday tables)
uv run powline rank sunday -r front-range
uv run powline rank --date 2026-12-12    # one specific day
uv run powline plan berthoud-pass        # write .md + .gpx to output/ for the coming Saturday
uv run powline plan berthoud-pass --date 2026-12-12 --partner "Sam"
```

For `rank` and `notify` the day is optional: without a day or `--date` they cover the coming weekend (Saturday and
Sunday on weekdays, today and tomorrow on Saturday, today on Sunday), and `notify` sends both days in one message.
`plan` defaults to the coming Saturday. `rank`, `notify` and `plan` fetch fresh data on their own when the
cache is missing or older than 1 h, so you rarely need `powline sync` by hand (use it in a timer, or to refresh
early). If the fetch fails they fall back to cached data and flag it as stale.

Settings live in `.env` (all optional):

```
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
EMERGENCY_CONTACT_NAME=
EMERGENCY_CONTACT_PHONE=
VEHICLE_INFO=           # optional, e.g. "Silver sedan, plate ABC-123"; goes in the check-in text
HOME_LAT=               # optional home location, e.g. 39.74 / -104.99; unset means every zone
HOME_LON=
MAX_RADIUS_MI=110       # with a home set, zones whose Plan A is farther than this are skipped
DEFAULT_REGION=         # optional: front-range, vail-summit, sawatch, aspen, gunnison, san-juans
SPORT=snowboard         # or splitboard / ski: long flat exits cost less when you can tour or skate out
DB_PATH=data/powline.duckdb
OUTPUT_DIR=output
```

Zone selection for `sync`, `rank`, `notify` and `outlook`: `--all` (every zone) beats `--region <slug>` / `-r`
(or `DEFAULT_REGION`), which beats the `MAX_RADIUS_MI` circle around `HOME_LAT`/`HOME_LON`. Resort boundary gate
zones are left out of every ranking unless you pass `--gates` (`rank`, `notify`, `watch`, `trip`).

## Commands

`powline <command> --help` lists every option.

| Command | What it does |
| --- | --- |
| `powline sync [-r R \| --all]` | Fetch CAIC polygons, SNOTEL, Open-Meteo into `data/powline.duckdb`; drops CAIC and forecast snapshots older than 7 days |
| `powline rank [day \| --date YYYY-MM-DD] [-r R \| --all] [--gates]` | Rich table ranking the selected zones |
| `powline outlook [-r R \| --all]` | Live 10-day snow/gust totals (forecast only, no CAIC rating or scoring) |
| `powline plan <zone> [--date YYYY-MM-DD] [--partner "Name"]` | Writes `output/<date>-<zone>.md` (briefing + check-in text) and `.gpx` |
| `powline notify [day \| --date YYYY-MM-DD] [-r R \| --all] [--gates]` | Telegram briefing (skipped if token/chat id unset) |
| `powline watch [--threshold-in 6.0] [--no-sync] [--all] [--gates]` | Weekend powder alarm for zones within `MAX_RADIUS_MI` of home (every zone with `--all` or no home; ignores region): Telegram only when a new trigger fires, otherwise silent |
| `powline log <zone> --quality 1-10 [--date YYYY-MM-DD] [--plan A\|B\|INBOUNDS] [--notes "..."]` | Field log (date defaults to today, plan to `A`): your quality rating stored next to the cached model score and telemetry, scored as of tour-day noon (log within a day or two, before the cache moves on) |
| `powline log --list` | Table of logged quality vs predicted score |
| `powline trip [--days 1-7] [--start YYYY-MM-DD] [--gates]` | Multi-day road trip: every region scored over the window (default: 3 days from the coming Friday; days past the 7-day forecast are skipped) |

Zone slugs by region:

- `front-range`: `berthoud-pass loveland-pass jones-pass butler-gulch brainard-lake hidden-valley cameron-pass`
- `vail-summit`: `vail-pass mayflower-gulch hoosier-pass`
- `sawatch`: `independence-pass-east monarch-pass`
- `aspen`: `mcclure-pass`
- `gunnison`: `kebler-pass washington-gulch`
- `san-juans`: `red-mountain-pass molas-pass wolf-creek-pass`
- Resort gates (`--gates` only): `loveland-gate a-basin-gate winter-park-gate` (front-range), `vail-gate`
  (vail-summit). One Plan A pin at the boundary gate, no Plan B.

Each zone has its own `treeline_m` for the Plan B band: 3350 m default (Front Range, Aspen), 3400 Berthoud Pass,
3500 Hoosier Pass, 3550 Mayflower Gulch, 3400 Sawatch/Gunnison, 3500 San Juans. Molas Pass has no Plan B (steep-only):
it is NO TOUR whenever Plan A is suppressed.

## Reading `rank` output

`rank` is a **trip-planning input**: it helps you decide where to look harder before you go. It is not a hazard
assessment and it does not replace the CAIC forecast, your field observations, or group decision-making. Read
this section once in full before you rely on any number in the table.

Example (`powline rank saturday`, run Friday 2026-12-04 for Saturday):

```
Zone                                              Score  CAIC            Base (72h SWE / depth)             Ridge wind         Safe aspect / band (ft)  Plan
Monarch Pass (unverified)                         57     3 Considerable  20" base (+0.6" / +5.0") +1" fcst  17 mph SW          N/NE 10,988-11,155       Plan B (<30° trees)
Berthoud Pass                                     55     2 Moderate      8" base (+0.4" / +0.0") +2" fcst   11G23 mph W        E/NE 10,568-11,857       Plan A (steep)
Twin Lakes / Independence Pass East (unverified)  50     3 Considerable  19" base (+0.4" / +2.0") +2" fcst  15G31 mph SW SLAB  E/NE 11,096-11,155       Plan B (<30° trees)
Hoosier Pass (unverified)                         48     2 Moderate      14" base (+0.3" / +1.0") +3" fcst  17 mph W SLAB      E/NE 10,833-10,991       Plan B (<30° trees)
```

`(unverified)` after a zone name means its Plan A/Plan B pins have not been checked on CalTopo yet.

Rows are sorted by **Score only**. A Considerable zone can rank above a Moderate one (Monarch above Berthoud here):
the danger rating changes the plan and subtracts points, but it does not move a zone to the bottom.

### `Score` (0-100): descent quality, not safety

The score estimates how good the descent is likely to be. **A high score never means lower hazard.** The things that
make snow good (fresh snow, wind-deposited snow, cold temperatures) are often the same things that build slabs.

| Term | Max | How it is computed |
| --- | --- | --- |
| New snow | 35 | `max(SNOTEL 72h depth change, model snowfall over the past 72 h)` + model snowfall over the **next 48 h from run time**. Full points at 12". |
| SWE | 10 | SNOTEL 72h SWE change (if missing, 10% of the new-snow figure). Full points at 1.2". |
| Wind loading | 15 | Share of the zone's primary descent aspects that are leeward to the window-mean wind (see `Ridge wind`). **Loaded aspects add points.** |
| Cold snow | 15 | Model 2 m temperature averaged from 72 h ago to tour day 16:00. Full points at ≤15 °F, zero at ≥32 °F. |
| Terrain | 25 | `2.5 × max(0, fall_line − round(k × flat_exit_mi))`, from the zone catalog, with `k` = 2 for `SPORT=snowboard` (default), 1 for `splitboard` and 0.5 for `ski`. Rewards direct fall lines and short flat exits. |
| Thin base | −10 | Below a 24" SNOTEL base: `−0.6` per inch short, capped at −10. Means early-season rocks and stumps. |
| Danger | −24 | Applies only when Plan A is suppressed: `−8 × (rating − 2)`, with no or expired rating counted as 3. That gives −8 at Considerable, −16 High, −24 Extreme, and −8 when wind-slab suppression happens at Low or Moderate. **Halved** when Plan B is sheltered trees. |

Rough bands: `75+` is a prime storm cycle, `55-74` a solid tour, `50-54` marginal, `<50` low-tide, wind-scoured or
thin. The practical ceiling is ~85-90, because big storms usually bring Considerable and its penalty.

The score is a **snapshot relative to when you run it**: the forward-48 h snowfall is counted from now, not from the
tour day. A Thursday score for Saturday and a Friday-night score for Saturday will differ. Re-run the evening
before.

### `CAIC`

The single `danger_level` CAIC is publishing **right now** for the forecast polygon that contains the zone's Plan A
point, with the name (1 Low … 5 Extreme). Keep in mind:

- It is the rating in force **when the data was synced**, not a forecast for the tour day. `rank saturday` run on
  Thursday shows Thursday's rating.
- On Sunday, if CAIC has not published a rating that covers Sunday yet, the latest unexpired rating is carried
  forward and marked `(est)`, e.g. `2 Moderate (est)`. It is an estimate: check the real Sunday forecast before you go.
- It is one number for the zone. It carries no elevation bands, no avalanche problems, no aspect/elevation rose, no
  likelihood or size. Read the full forecast at [avalanche.state.co.us](https://avalanche.state.co.us) for all of that.
- `No CAIC rating` (no polygon matched, or the rating expired) is **treated as Considerable**: Plan A suppressed,
  Considerable penalty applied.

### `Base (72h SWE / depth)` and `+N" fcst`

Format: `20" base (+0.6" / +5.0") +1" fcst`.

- **`20" base`**: latest snow depth at the zone's SNOTEL station. Omitted when the depth sensor is missing or more
  than a day behind the station's newest reading (a dead sensor).
- **`(+0.6" / +5.0")`**: change over the last 72 h in **SWE** (water) and **snow depth**, signed. A negative depth
  change means settlement or melt, not new snow. `n/a` means a sensor is missing or dead for that window.
  New-snow density (SWE ÷ depth) only appears in the `plan` briefing.
- **`+1" fcst`** (cyan): Open-Meteo model snowfall for the **tour calendar day** (00-24 h). Shown only when ≥0.5".
  The Telegram card uses the same figure.
- The station is the nearest SNOTEL above 9,000 ft within 40 km of Plan A. It is a single point, often in a sheltered
  clearing at a different elevation and aspect than your line. Treat it as a trend, not as what you will find on
  the slope.

### `Ridge wind`

Format: `15G31 mph SW` or `17 mph W`.

- **Speed** (`15`): mean Open-Meteo **80 m model wind** at the Plan A grid point, 06:00-16:00 on the tour day. This is
  a weather-model value at a coarse grid cell, not a ridgetop station.
- **`G31`**: the 06:00-16:00 peak of the 80 m wind and 10 m gusts. Shown only when it is ≥10 mph above the mean.
- **Direction** (`SW`): the wind is **from** this direction. It is the vector mean over the **whole window** (72 h ago
  to tour day 16:00), not just the tour day, because that is when loading happened.
- If the tour day is beyond the forecast, the window mean speed is shown with no gust.

**The speed and the loading/slab logic use different windows.** Loading uses the window-mean speed and direction:
under 10 mph nothing counts as loaded; at or above, the three aspects within ±67.5° of downwind are leeward (wind
from W loads NE/E/SE). A calm tour-day number can sit next to heavily loaded aspects.

### `SLAB`

A red `SLAB` means that at some hour in the window (72 h ago to tour day 16:00) the 80 m wind was **>25 mph** with
**≥0.02" snowfall** in that hour or the 6 h before. It flags recent wind-slab formation, so it can appear next to a
light tour-day wind (`9 mph W SLAB`). When SLAB is set and **every** Plan A aspect is leeward, Plan A is suppressed
even at Low/Moderate (Hoosier Pass above).

### `Safe aspect / band (ft)`

Read "safe" as **"not wind-loaded according to the model wind."** It says nothing about persistent slabs, wet
snow, cornices, terrain traps or anything else in the CAIC problem list.

- **Plan A**: Plan A's catalog aspects minus the leeward ones. The band runs from the Plan B pin elevation to the
  Plan A pin elevation.
- **Plan B**: Plan B's catalog aspects. The band runs from the Plan B pin elevation to the zone's `treeline_m`.
- These are elevations of the catalog pins, **not** CAIC's Below/Near/Above Treeline bands.
- If every Plan A aspect is leeward but SLAB is off, Plan A stays recommended and this column lists the loaded
  aspects anyway (there is no unloaded option). A red `⚠ Every Plan A aspect is wind-loaded` line under the table
  names those zones.

### `Plan`

- **`Plan A (steep)`**: the catalog's ≥30° line. Offered only at Low/Moderate with a current rating and no
  slab-driven suppression.
- **`Plan B (<30° trees)`**: the catalog's lower-angle, below-treeline gladed alternative. Chosen at Considerable, with
  no or expired rating, or when SLAB plus all-aspects-loaded suppresses Plan A. Below 30° is the catalog's slope
  estimate: check for steeper rollovers and for runout from steeper terrain above.
- **`NO TOUR`**: High or Extreme. Stay out of avalanche terrain.
- **`Stay inbounds`**: a resort gate zone whenever Plan A is suppressed (Considerable and up, or no rating). Patrolled
  terrain stays open, so the danger penalty is a flat -4 instead of the Plan B penalty.

With no Plan B pin, Plan A's band runs from `treeline_m` to the Plan A pin.

These are threshold rules, not an ATES rating, and not the decision your group makes at the trailhead.

### Spring corn

On a tour day with an overnight (00-06) low under 30°F, a daytime (08-16) high of 33°F or more (or a freezing level
above Plan A) and under 1" of new snow, the briefing's tactical notes add `Optimal corn window:` per Plan A aspect (only when Plan A is recommended):
E/SE ~09:00-11:30, S ~10:30-13:00, SW/W ~12:00-14:30, later if the warm-up is late. N/NE/NW-only lines read
"Minimal solar softening". Temperatures are Open-Meteo at the summit, lapse-adjusted to Plan A.

### Red lines under the table

Five conditions print as `⚠` lines under the table, each followed by the affected zones (or `all zones`):
CAIC rating expired, forecast cache >12 h old, SNOTEL >48 h old, High/Extreme, and every Plan A aspect
wind-loaded. Every other flag (thin base, wind loading by aspect, "avoid wind-loaded X") appears only in the
`powline plan <zone>` briefing. **Run `plan` on any zone you are seriously considering.**

### What powline does not know

Avalanche problem types, persistent weak layers, recent avalanche activity, field observations (cracking,
collapsing, whumpfs), snowpack tests, terrain traps, cornices, your group's experience or the human factors on
the day. Those come from the CAIC forecast and observations and from your own field assessment.

## How it decides

- CAIC zones are never hardcoded: each zone's Plan A point is matched by point-in-polygon against the polygons
  CAIC is publishing now.
- Score (0-100): new snow 35, SWE 10, wind loading onto the zone's aspects 15, cold snow 15, fall-line/flat-exit 25,
  minus a thin-base penalty (up to 10) and a penalty when Plan A is suppressed (halved if Plan B is sheltered trees).
  See [Reading `rank` output](#reading-rank-output) for the formulas.
- Hard overrides: CAIC 3 **or no/expired CAIC rating** suppresses the steep Plan A and recommends the <30° Plan B.
  CAIC 4-5 gives **NO TOUR**. Ridge wind (80 m) > 25 mph during or within 6 h after snowfall raises a wind-slab
  flag; if every Plan A aspect is then wind-loaded, Plan A is suppressed too.
- `watch` fires a **powder dump** when tour-day forecast snow is at or above `--threshold-in`, and a **post-storm
  green light** when a zone's CAIC rating drops from Considerable+ in the snapshot ~20 h older than the latest (about
  one CAIC issuance back) to Low/Moderate now with
  at least 0.5" of 72 h SWE. Each (date, zone, trigger) is recorded in `watch_alerts` after a successful send, so a
  frequent timer never repeats an alert. When Telegram isn't configured, `watch` prints the alert and doesn't
  record it, so it fires again on the next run while the condition still holds.
- `trip` scores every zone for each day in the window, groups them by region and flags any region whose average beats
  your home region (`DEFAULT_REGION`, else the region nearest `HOME_LAT`/`HOME_LON`) by 8+ points; with neither
  set there is no home region to compare against. CAIC ratings beyond the published day are whatever is current, so treat later days
  as forecast-only.
- Stale data is flagged, not hidden: forecast cache older than 12 h, SNOTEL older than 48 h, expired CAIC rating.
- The nearest station above 9,000 ft within 40 km is cached per zone on first sync.

## Weekly timer (Thursday 18:00 Mountain, systemd user units)

`~/.config/systemd/user/powline.service`:

```ini
[Unit]
Description=powline weekend briefing

[Service]
Type=oneshot
WorkingDirectory=%h/powline
ExecStart=/usr/bin/env uv run powline notify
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
