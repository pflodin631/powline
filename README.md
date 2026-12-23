# powline

Weekend backcountry ski and snowboard trip planning for Colorado: 18 zones across the Front Range, Vail & Summit,
Sawatch, Aspen, Gunnison and the San Juans, plus 4 resort boundary gates. It pulls CAIC danger ratings, SNOTEL
snowpack and Open-Meteo ridge-top weather, scores the zones, and writes a briefing and GPX. Set a home location to
limit it to zones within `MAX_RADIUS_MI`; without one it uses every zone.

**powline is a planning aid, not an avalanche forecast.** Read the full CAIC forecast, and check the lines in
`src/powline/zones.py` on CalTopo or Garmin Explore before you rely on them. All 22 zones are `verified=True` (Plan
A/Plan B pins audited on CalTopo, elevations from USGS EPQS), but slope bands are still approximate.

## Step by step (first time)

New to this? Do these steps in order. Type each command in a terminal and press Enter.

1. **Install uv.** It runs powline for you.
   `curl -LsSf https://astral.sh/uv/install.sh | sh`
   Then close the terminal and open a new one.
2. **Get powline.**
   `git clone https://github.com/pflodin631/powline.git && cd powline`
3. **Set it up.** This takes a minute the first time.
   `uv sync`
4. **Tell it where you live (optional).** Run `cp .env.example .env`, open `.env` in a text editor, remove the `#`
   in front of `HOME_LAT` and `HOME_LON`, and put in your own numbers. Without this, powline looks at every zone in
   Colorado.
5. **See which zones look good this weekend.**
   `uv run powline rank`
   You get a table. Higher score means better snow. **It does not mean safer.** Look at the `Plan` column too.
6. **Pick a zone and make your plan.** Use the zone's short name from the list under [Commands](#commands), e.g.
   `uv run powline plan berthoud-pass`
   This writes two files to the `output` folder: a `.md` briefing to read and a `.gpx` file for your GPS or phone map.
7. **Read the briefing.** It shows the plan, the safe aspects, the turnaround time and a text to send a friend
   before you leave.
8. **Read the real avalanche forecast** at [avalanche.state.co.us](https://avalanche.state.co.us). Always. powline
   is a helper, not the forecast.
9. **Send the check-in text** from the briefing to someone who stays home, so they know where you are and when to
   worry.
10. **Go, and turn around on time.** If it feels wrong out there, go home.

Want to add your own spot? Run `uv run powline guide caltopo`, then `uv run powline add` and answer the questions.

## Quick start

Needs [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 for you).

```sh
uv sync                                  # install
cp .env.example .env                     # optional: Telegram, home location, region
uv run powline rank                      # rank zones for the coming weekend (Saturday + Sunday tables)
uv run powline rank sunday -r front-range
uv run powline rank --date 12/12         # one specific day (also 12/12/2026 or 2026-12-12)
uv run powline rank --week next          # whole Mon-Sun week: this, next, or a date (12/20)
uv run powline rank --from 12/10 --to 12/14   # inclusive date range
uv run powline plan berthoud-pass        # write .md + .gpx to output/ for the coming Saturday
uv run powline plan berthoud-pass --date 2026-12-12 --partner "Sam"
```

For `rank` and `notify` the day is optional: without a day or `--date` they cover the coming weekend (Saturday and
Sunday on weekdays, today and tomorrow on Saturday, today on Sunday), and `notify` sends both days in one message.
For a longer look use `--week this|next|<date>` (the Monday-Sunday week containing that date) or
`--from 12/10 --to 12/14` (inclusive range). Days in the past or beyond the 16-day forecast are dropped, with a note.
`plan` defaults to the coming Saturday. `rank`, `notify` and `plan` fetch fresh data themselves when the cache is
missing or older than 1 h, so you rarely need to run `powline sync` (it is there for timers and early refreshes).
If a source fails they use its cached data and print a red `DATA NOT UP TO DATE` banner naming each failed source (once, after the tables; `notify` also adds it to the Telegram message, and `watch` prints it to stderr so cron mails it).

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

For Telegram, create a bot with @BotFather to get the token, send the bot a message, then open
`https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id` from the reply.

Zone selection for `sync`, `rank`, `notify` and `outlook`: `--all` (every zone) beats `--region <slug>` / `-r`
(or `DEFAULT_REGION`), which beats the `MAX_RADIUS_MI` circle around `HOME_LAT`/`HOME_LON`. Resort boundary gate
zones are left out of every ranking unless you pass `--gates` (`rank`, `notify`, `watch`, `trip`). `sync --all` still fetches the gate zones, so `--gates` works from cache.

Resort region for `powline resorts` (`front-range`, `central`, `northern`, `san-juan`): `--region` beats
`POWLINE_RESORT_REGION` (read from the environment, not `.env`), which beats `default_resort_region = "central"` in
`~/.config/powline/config.toml` (set `POWLINE_CONFIG_FILE` in the environment to use another path), which beats
`front-range`. `--all` shows all 17 resorts statewide.

## Commands

`powline <command> --help` lists every option.

| Command | What it does |
| --- | --- |
| `powline sync [-r R \| --all]` | Fetch CAIC polygons, SNOTEL, Open-Meteo concurrently into `data/powline.duckdb`; a failing source doesn't stop the rest, is listed loudly, and makes the command exit 1; drops CAIC, forecast and resort-report snapshots older than 7 days |
| `powline rank [day \| --date D \| --week this\|next\|D \| --from D --to D] [-r R \| --all] [--gates]` | Rich table ranking the selected zones |
| `powline rank-all [day \| --date D \| --week this\|next\|D \| --from D --to D] [-r R \| --all] [--gates]` | One table per day ranking resorts and backcountry zones together by score, with a Type column. Resort gate zones are left out unless you pass `--gates`. `-r` narrows the zones only; resorts follow `POWLINE_RESORT_REGION` (default `front-range`), or all 17 with `--all`. Resort scores ignore CAIC and wind-loading, so they are not a like-for-like safety comparison |
| `powline resorts [-r R \| --all] [--pass ikon\|epic\|independent] [--date D] [--days 2] [--no-sync]` | Inbounds powder score (0-100) for Colorado resorts, one table per day: SNOTEL + mid-mountain Open-Meteo, plus live lift/run counts and 24h/72h snow from OnTheSnow when reachable (SNOTEL-only otherwise). Default window: today + tomorrow, or Sat-Sun when run Thu/Fri. Ignores CAIC and wind-loading; gusts at the resort's wind-hold speed flag `WIND HOLD RISK`. Syncs only the selected resorts. A resort with no cached forecast is left out, with a yellow note giving the count; an unmeasured 72h snow shows `-` |
| `powline outlook [-r R \| --all]` | Live 10-day snow/gust totals (forecast only, no CAIC rating or scoring) |
| `powline plan <zone> [--date YYYY-MM-DD] [--partner "Name"]` | Writes `output/<date>-<zone>.md` (briefing + check-in text) and `.gpx` |
| `powline export <zone> \| --all` | Writes `output/powline-<zone>.gpx` (or `powline-all.gpx`, gates and your own spots included): Plan A, Plan B and recon pins as waypoints, ready to import into CalTopo, Garmin Explore or any GPX app. Offline, no sync needed |
| `powline notify [day \| --date D \| --week this\|next\|D \| --from D --to D] [-r R \| --all] [--gates]` | Telegram briefing (skipped if token/chat id unset) |
| `powline watch [--threshold-in 6.0] [--no-sync] [--all] [--gates]` | Weekend powder alarm for zones within `MAX_RADIUS_MI` of home (every zone with `--all` or no home; ignores region): Telegram only when a new trigger fires, otherwise silent |
| `powline log <zone> --quality 1-10 [--date YYYY-MM-DD] [--plan A\|B\|INBOUNDS\|RECON] [--notes "..."]` | Field log (date defaults to today, plan to `A`): your quality rating stored next to the cached model score and telemetry, scored as of tour-day noon (log within a day or two, before the cache moves on) |
| `powline log --list` | Table of logged quality vs predicted score |
| `powline trip [--days 1-16] [--start YYYY-MM-DD] [--gates]` | Multi-day road trip: every region scored over the window (default: 3 days from the coming Friday, or from today on a weekend; days past the 16-day forecast are skipped) |
| `powline add [--name N --plan-a LAT,LON --plan-b LAT,LON -r R --gate \| --recon --approach-mi M --flat-exit-mi M --beta "..."]` | Add your own spot (asks for what you leave out); see [Your own spots](#your-own-spots) |
| `powline guide caltopo` | CalTopo layers, slope-shading colors and where to put Plan A, Plan B and recon pins ([docs/caltopo-guide.md](docs/caltopo-guide.md)) |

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

## Your own spots

`powline add` saves a spot to `~/.config/powline/zones.toml` (set `POWLINE_ZONES_FILE` in the environment to use
another file). It then works in `rank`, `plan`, `notify`, `watch`, `trip` and `log` like a built-in zone, and `rank`
tags it `(custom)`. Place the pins first: `powline guide caltopo`.

- It measures each pin with USGS EPQS: elevation, plus slope and downhill aspect from points 30 m north, south,
  east and west. That takes 30-60 s, and EPQS covers the US only.
- It warns when Plan A measures under 28° or over 45°, when a recon pin or Plan B measures 30° or more, and when
  Plan B sits at or above the region's treeline. In a terminal it asks before saving a spot with warnings; from a
  script it saves nothing and exits with code 1.
- It prints the nearest SNOTEL station. `sync` finds the same station itself, so it is not saved in `zones.toml`.
- Defaults you can change in `zones.toml`: `fall_line = 6` (the catalog median; it drives the Terrain score),
  `turnaround = "12:30"`, the region's most common `treeline_m`, and `verified = true`.
- A spot you write by hand needs `slope_deg` on every pin, e.g. `slope_deg = [30, 38]`; without it powline stops
  with "Bad custom zones file". Without `verified = true` it shows `(unverified)` and `watch` skips it.
- `--recon` saves one pin under 30° for conditions only. It is scored like any zone, but its plan is
  `Recon (<30°)`, never Plan A or B, and it falls back to NO TOUR at High or Extreme danger or when the CAIC rating
  is missing or expired.

## Reading `rank` output

`rank` helps you decide which zones to look at harder before you go. It is not a hazard assessment and does not
replace the CAIC forecast, your field observations, or your group's decisions. Read this section before you rely
on any number in the table.

Example (`powline rank saturday`, run Friday 2026-12-04 for Saturday):

```
Zone                                 Score  CAIC            Base (72h SWE / depth)   Ridge wind         Safe aspect / band (ft)  Plan
Monarch Pass                         57     3 Considerable  20" (+0.6" / +5.0") +1"  17 mph SW          N/NE 10,988-11,155       Plan B (<30° trees)
Berthoud Pass                        55     2 Moderate      8" (+0.4" / +0.0") +2"   11G23 mph W        E/NE 10,568-11,857       Plan A (steep)
Twin Lakes / Independence Pass East  50     3 Considerable  19" (+0.4" / +2.0") +2"  15G31 mph SW SLAB  E/NE 11,096-11,155       Plan B (<30° trees)
Hoosier Pass                         48     2 Moderate      14" (+0.3" / +1.0") +3"  17 mph W SLAB      E/NE 10,833-10,991       Plan B (<30° trees)
```

A zone whose pins have not been checked on CalTopo gets `(unverified)` after its name. No zone has that tag today.

Each row stays on one line. In a terminal narrower than the table, cells are cut off with `…`, so widen it.

Rows are sorted by Score alone, so a Considerable zone can rank above a Moderate one (Monarch above Berthoud here).
The danger rating changes the plan and subtracts points; it does not push a zone to the bottom.

### `Score` (0-100): descent quality, not safety

The score estimates how good the descent is likely to be. **A high score never means lower hazard.** Fresh snow
and cold temperatures make good snow, and they often build slabs too.

| Term | Max | How it is computed |
| --- | --- | --- |
| New snow and SWE | 55 | Average of two terms, each 0-1: depth (`max(SNOTEL 72h depth change, model snowfall over the past 72 h)` + model snowfall in the 48 h before tour-day 16:00 (from now at the earliest); full at 12") and water equivalent (SNOTEL 72h SWE change, or 10% of the depth figure, plus 10% of the forecast snow; full at 1.2"). Snow already on the ground counts `1 - days_out/4` of its depth, so it is gone for a tour day 4 or more days out. Wind loading earns no points: it only picks the safe aspects. |
| Cold snow | 20 | Model 2 m temperature averaged from 72 h ago to tour day 16:00 (never more than the 7 days before it). Full points at ≤15 °F, zero at ≥32 °F. |
| Terrain | 25 | `2.5 × max(0, fall_line − round(k × flat_exit_mi))`, from the zone catalog, with `k` = 2 for `SPORT=snowboard` (default), 1 for `splitboard` and 0.5 for `ski`. Rewards direct fall lines and short flat exits. |
| Thin base | −10 | Below a 24" SNOTEL base: `−0.6` per inch short, capped at −10. Stands in for early-season rocks and stumps. |
| Danger | −24 | Applies only when Plan A is suppressed: `−8 × (rating − 2)`, with no or expired rating counted as 3. That gives −8 at Considerable, −16 High, −24 Extreme, and −8 when wind-slab suppression happens at Low or Moderate. Halved when Plan B is sheltered trees. |

Rough bands: `75+` is a prime storm cycle, `55-74` a solid tour, `50-54` marginal, and `<50` low-tide,
wind-scoured or thin. Scores rarely pass 85-90, because big storms usually bring Considerable and its penalty.

The score depends on when you run it, because the forecast snowfall is counted from now, not from the tour
day. A Thursday score for Saturday and a Friday-night score for Saturday will differ, so re-run it the evening
before.

### `CAIC`

The `danger_level` CAIC is publishing now for the forecast polygon that contains the zone's Plan A point, with its
name (1 Low … 5 Extreme).

- It is the rating in force when the data was synced, not a forecast for the tour day. `rank saturday` run on
  Thursday shows Thursday's rating.
- On Sunday, if CAIC has not published a rating that covers Sunday yet, the latest unexpired rating is carried
  forward and marked `(est)`, e.g. `2 Moderate (est)`. It is an estimate: check the real Sunday forecast before you go.
- It is one number for the zone, without elevation bands, avalanche problems, the aspect/elevation rose, likelihood
  or size. The full forecast at [avalanche.state.co.us](https://avalanche.state.co.us) has those.
- `No CAIC rating` (no polygon matched, or the rating expired) counts as Considerable: Plan A is suppressed and the
  Considerable penalty applies.
- A tour day 7 or more days out gets no rating either, because today's rating does not reach that far. It is treated
  like `No CAIC rating` and a red `Tour day beyond CAIC's reach` line names the affected zones.

### `Base (72h SWE / depth)` and forecast snow

Format: `20" (+0.6" / +5.0") +1"`.

- `20"`: base, the latest snow depth at the zone's SNOTEL station. Omitted when the depth sensor is missing or more
  than a day behind the station's newest reading (a dead sensor).
- `(+0.6" / +5.0")`: signed change over the last 72 h in SWE (water) and snow depth. A negative depth
  change means settlement or melt, not new snow. `n/a` means a sensor is missing or dead for that window.
  New-snow density (SWE ÷ depth) only appears in the `plan` briefing.
- `+1"` (cyan, after the brackets): Open-Meteo model snowfall for the tour calendar day (00-24 h). Shown only when it
  rounds to at least 1".
  The Telegram card uses the same figure.
- The station is the nearest SNOTEL above 9,000 ft within 40 km of Plan A: a single point, often in a sheltered
  clearing at a different elevation and aspect than your line. Use it for the trend; the slope will differ.

### `Ridge wind`

Format: `15G31 mph SW` or `17 mph W`.

- Speed (`15`): mean Open-Meteo 80 m model wind at the Plan A grid point, 06:00-16:00 on the tour day. It comes from
  a coarse model grid cell, not a ridgetop station.
- `G31`: the 06:00-16:00 peak of the 80 m wind and 10 m gusts. Shown only when it is ≥10 mph above the mean.
- Direction (`SW`): where the wind comes from, as the vector mean over the whole window (72 h ago to tour day
  16:00, never more than the 7 days before it), because loading happens over that whole period.
- If the tour day is beyond the forecast, the window mean speed is shown with no gust.

**The speed and the loading/slab logic use different windows.** Loading uses the window-mean speed and direction:
under 10 mph nothing counts as loaded; at or above, the three aspects within ±67.5° of downwind are leeward (wind
from W loads NE/E/SE). A calm tour-day number can sit next to heavily loaded aspects.

### `SLAB`

A red `SLAB` means that at some hour in the window (72 h ago to tour day 16:00, never more than the 7 days
before it) the 80 m wind was >25 mph with
≥0.02" snowfall in that hour or the 6 h before. It flags recent wind-slab formation, so it can appear next to a
light tour-day wind (`9 mph W SLAB`). When SLAB is set and every Plan A aspect is leeward, Plan A is suppressed
even at Low/Moderate (Hoosier Pass above).

### `Safe aspect / band (ft)`

"Safe" means not wind-loaded according to the model wind. It says nothing about persistent slabs, wet
snow, cornices, terrain traps or anything else in the CAIC problem list.

- Plan A: Plan A's catalog aspects minus the leeward ones. The band runs from the Plan B pin elevation to the
  Plan A pin elevation.
- Plan B: Plan B's catalog aspects. The band runs from the Plan B pin elevation to the zone's `treeline_m`.
- These are elevations of the catalog pins, not CAIC's Below/Near/Above Treeline bands.
- If every Plan A aspect is leeward but SLAB is off, Plan A stays recommended and this column lists the loaded
  aspects anyway in yellow with a `*` (e.g. `E/NE* 10,568-11,857`), since there is no unloaded option. A red
  `⚠ Every Plan A aspect is wind-loaded (*)` line under the table names those zones.

### `Plan`

- `Plan A (steep)`: the catalog's ≥30° line. Offered only at Low/Moderate with a current rating and no
  slab-driven suppression.
- `Plan B (<30° trees)`: the catalog's lower-angle, below-treeline gladed alternative. Chosen at Considerable, with
  no or expired rating, or when SLAB plus all-aspects-loaded suppresses Plan A. The 30° figure is the catalog's
  estimate, so check for steeper rollovers and for runout from steeper terrain above.
- `NO TOUR (High/Extreme)`: High or Extreme. Stay out of avalanche terrain.
- `NO TOUR (no Plan B)`: Plan A is suppressed and the zone has no Plan B (Molas Pass, or your own spot without one).
- `NO TOUR (no rating)`: a zone that would fall back to NO TOUR has no current CAIC rating (a recon spot, or a
  zone without Plan B).
- `Recon (<30°)`: a custom `--recon` spot at Low, Moderate or Considerable. Conditions only, no Plan A/B advice. It
  turns to `NO TOUR (High/Extreme)` at High or Extreme and `NO TOUR (no rating)` when the CAIC rating is missing or
  expired.
- `Stay inbounds`: a resort gate zone whenever Plan A is suppressed (Considerable and up, or no rating). Patrolled
  terrain stays open, so the danger penalty is a flat -4 instead of the Plan B penalty.

With no Plan B pin, Plan A's band runs from the zone's `exit_elev_m` (the road or trailhead at the bottom of the
descent) to the Plan A pin, or from `treeline_m` when no exit elevation is set.

These are threshold rules. They are not an ATES rating, and your group still makes the call at the trailhead.

### Spring corn

On a tour day with an overnight (00-06) low under 30°F, a daytime (08-16) high of 33°F or more (or a freezing level
above Plan A) and under 1" of new snow, the briefing's tactical notes add `Optimal corn window:` per Plan A aspect
when Plan A is recommended: E/SE ~09:00-11:30, S ~10:30-13:00, SW/W ~12:00-14:30, later if the warm-up is late.
A window that would start at or after the zone's turnaround is left out.
N/NE/NW-only lines read "Minimal solar softening". Temperatures are Open-Meteo at the summit, lapse-adjusted to Plan A.

### Red lines under the table

Six conditions print as `⚠` lines under the table, each followed by the affected zones (or `all zones`):
CAIC rating expired, tour day beyond CAIC's reach, forecast cache >12 h old, SNOTEL >48 h old, High/Extreme, and
every Plan A aspect wind-loaded. Every other flag (thin base, wind loading by aspect, "avoid wind-loaded X") appears only in the
`powline plan <zone>` briefing, so run `plan` on any zone you are seriously considering.

### What powline does not know

powline has no data on avalanche problem types, persistent weak layers, recent avalanche activity, field
observations (cracking, collapsing, whumpfs), snowpack tests, terrain traps, cornices, your group's experience or
the human factors on the day. Get those from the CAIC forecast and observations and from your own field assessment.

## How `watch` and `trip` decide

Scores and plans work as in [Reading `rank` output](#reading-rank-output).

- `watch` fires a powder dump when tour-day forecast snow is at or above `--threshold-in`, and a post-storm green
  light when a zone's CAIC rating drops from Considerable+ in the snapshot ~20 h older than the latest (about one
  CAIC issuance back) to Low/Moderate now, with at least 0.5" of 72 h SWE. Each (date, zone, trigger) is recorded
  in `watch_alerts` after a successful send, so a frequent timer never repeats an alert. When Telegram isn't
  configured, `watch` prints the alert without recording it, so it fires again on each run while the condition holds.
- `trip` scores every zone for each day in the window, groups them by region and flags any region whose average beats
  your home region (`DEFAULT_REGION`, else the region nearest `HOME_LAT`/`HOME_LON`) by 8+ points; with neither
  set there is no home region to compare against. Days after the published CAIC day reuse the current rating, so
  treat them as forecast-only.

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
