# Changelog

## Unreleased

## 0.10.1 - 2026-12-27

### Fixed
- powline starts on Windows: `tzdata` is now a dependency, so the `America/Denver` time zone is always available.
- Files are read and written as UTF-8, and piped or redirected output no longer crashes on symbols like `⚠`. A
  `zones.toml` saved in another encoding with non-ASCII characters is now reported as bad; re-save it as UTF-8.

## 0.10.0 - 2026-12-23

### Fixed
- Lift/run counts, base and 72h snow from OnTheSnow parse again after the site's redesign, and Purgatory matches
  its new slug. 24h snow is now read too, so resort scores can shift. A page that loads but yields no resorts is
  reported as a failed source.

### Changed
- Resort and zone scores are tour-aware: snow already on the ground fades over 4 days, so a far-out tour day is judged
  on forecast snow. Cold smoke, warm freezing level and wind now ramp instead of switching at one threshold.
- Resort scores average SNOTEL and OnTheSnow by how well the station represents the resort (distance and elevation),
  instead of taking the larger. A report far above SNOTEL is ignored as an outlier when the station is a good proxy.
- Zone scores no longer award points for wind loading, and depth and SWE are averaged rather than added.
- `powline resorts` shows the tour-day freezing level.

## 0.9.1 - 2026-12-08

### Added
- `powline rank-all` ranks resorts and backcountry zones together in one table per day. Resort gate zones are
  left out unless you pass `--gates`.

### Changed
- The forecast window is 16 days, Open-Meteo's maximum (was 7). `rank`, `notify`, `plan`, `resorts` and `outlook`
  can look 16 days out, and `trip --days` accepts 1-16. `outlook` stays at 10 days.
- Wind, temperature and slab risk use at most the 7 days before the tour day, so a far-out tour day no longer
  averages a week or more of future wind into near-certain slab risk.
- A tour day 7 or more days out gets no CAIC rating, since today's rating does not reach that far. It is treated
  like a missing rating (Plan A suppressed) and shows a red `Tour day beyond CAIC's reach` line.
- README: documented the 7-day wind window, the beyond-reach alert (now six red lines under `rank`), the exit
  elevation behind the Plan A band on zones without Plan B, and the corn window's turnaround cutoff.

## 0.9.0 - 2026-12-07

### Fixed
- Resort scores no longer drop when SNOTEL snow depth settles; an unmeasured 72h snow shows `-` instead of `0"`.
- `rank` shows `NO TOUR (no rating)` or `NO TOUR (no Plan B)` when that is the reason, instead of claiming
  High/Extreme at Considerable or without a rating.
- On zones without a Plan B (Molas Pass and the resort gates), the Plan A band now runs down to the exit elevation
  instead of treeline.
- `sync --all` also fetches the resort gate zones, so `--gates` works from cache.
- `rank` rows stay on one line: cells are shorter and cut off with `…` in a narrow terminal.

### Changed
- `sync` fetches CAIC, SNOTEL and Open-Meteo at the same time, so it takes about as long as the slowest source.
- A failing source no longer aborts `sync`: the others still run and the failed one keeps its cached data.
  `sync` lists the failures and exits 1.

### Added
- `powline resorts`: inbounds powder scores for 17 Colorado resorts from SNOTEL, mid-mountain Open-Meteo forecasts and
  OnTheSnow lift/run counts. `--region` (or `POWLINE_RESORT_REGION` / `default_resort_region` in the config file),
  `--all` for statewide, `--pass ikon|epic|independent`, `--date`, `--days` and `--no-sync`.
- `powline export` writes zone pins as GPX.
- `--date`, `--from`, `--to` and `--start` also accept `MM-DD`.
- `rank` and `notify` take `--week this|next|<date>` (the Monday-Sunday week containing that date) and `--from`/`--to` for an inclusive date range. Days in the past or beyond the 7-day forecast are dropped with a note.
- `rank`, `plan`, `trip` and `watch` print a red `DATA NOT UP TO DATE` banner naming each source that failed to refresh (once per run); `notify` also adds it to the Telegram message.

## 0.8.0 - 2026-12-04

### Added
- Your own spots: `powline add` measures each pin's elevation, slope and aspect with USGS EPQS, warns about
  terrain that breaks the Plan A/Plan B/recon rules, and saves the spot to `~/.config/powline/zones.toml`
  (`POWLINE_ZONES_FILE` overrides). Custom spots work in every command and show `(custom)` in `rank`.
- `--recon` spots: one <30° pin for conditions only, planned as `Recon (<30°)` and NO TOUR at High/Extreme or
  without a current CAIC rating. `log --plan RECON` records them.
- `powline guide caltopo`: where to place Plan A, Plan B and recon pins in CalTopo.
- README: a step-by-step guide for first-time users and Telegram setup.

### Changed
- From a script (no terminal), `powline add` saves nothing and exits 1 when a terrain warning fires.
- Every pin needs `slope_deg`; a hand-written spot without it is rejected as a bad custom zones file.

## 0.7.3 - 2026-12-04

### Fixed
- `powline plan` labels Plan B in the terminal summary as recommended or not recommended, matching the `.md`.
  On a no-tour day it no longer shows as a plain pin.
- The forward snowfall figure says how many hours it really covers, e.g. `0.3" next 26h (to tour-day 16:00)`.
  It was labeled "next 48h" even when the window stopped at the tour day.
- When every Plan A aspect is wind-loaded, safe aspects read `none unloaded (N)` in the summary, `.md`, check-in
  SMS and `rank` table, instead of listing the loaded aspects as if they were safe.

## 0.7.2 - 2026-12-04

### Added
- `powline plan` prints a readable summary in the terminal: score and plan, CAIC danger (with a recheck note when
  the rating is estimated), snow, wind and temperature, Plan A/B pins, safe aspects, turnaround and overdue times,
  and warnings. The `.md` briefing is unchanged.
- `--date` (and `trip --start`) accept `MM/DD/YYYY` and `MM/DD` as well as `YYYY-MM-DD`. Without a year, the date
  resolves to the year that puts it nearest today, so `01/03` in December means next January.

## 0.7.1 - 2026-12-04

### Fixed
- `powline watch` exits with an error when no zone is within `MAX_RADIUS_MI` of home, instead of silently watching
  nothing (a cron alarm that never fires). Use `--all` or raise `MAX_RADIUS_MI`.

## 0.7.0 - 2026-12-04

### Added
- `powline watch --all`: `watch` now alerts only on zones within `MAX_RADIUS_MI` of home (every zone when no home is
  set); pass `--all` to watch the whole catalog.
- One-line `local_beta` for the 11 Vail & Summit, Sawatch, Aspen, Gunnison and San Juan zones.

### Changed
- All 22 zones are `verified=True`: Plan A/Plan B pins audited on CalTopo, with fresh USGS EPQS elevations. `rank`
  and `plan` no longer show unverified warnings.
- Spot aspects are measured from USGS EPQS terrain at each pin (gates keep their descent aspects), and moved spots
  are renamed to match. Monarch Pass Plan A moves to a 37° NE line (the old pin measured 14°).
- Each zone's `aspects` is exactly the union of its Plan A and Plan B aspects, so wind loading only counts against
  slopes the zone actually uses. Rankings shift accordingly.
- Molas Pass is steep-only: no Plan B, so it is NO TOUR whenever Plan A is suppressed.
- Treeline raised to 3400 m at Berthoud Pass, 3500 m at Hoosier Pass and 3550 m at Mayflower Gulch so Plan B sits
  below it; `summit_m` raised where the measured Plan A sat above it (Butler, Vail Pass, Kebler, Winter Park gate).

## 0.6.3 - 2026-12-04

### Fixed
- The `plan` briefing printed two unlabeled freezing levels; it is now one line with the tour-day daytime max and
  the current level in brackets: `17°F / 8,071 ft (now 8,005 ft, falling)`.
- The briefing's wind lines now say which window they use: the ridge-wind line shows the tour-day mean plus the
  window mean and max, and the loading flag reads `Window-mean wind 20 mph from SW loading …`.

## 0.6.2 - 2026-12-04

### Fixed
- `--region` / `-r` and `DEFAULT_REGION` were ignored when `HOME_LAT`/`HOME_LON` were unset (since 0.6.0), so
  `sync`, `rank`, `notify` and `outlook` used every zone. The region now applies with or without a home location.

### Changed
- README matches the CLI: `powline <command> --help`, `log` and `trip` defaults, `watch` ignoring region and home
  radius, `sync` dropping snapshots older than 7 days, the zero floor on the terrain score, and the 1 h auto-sync age
  (it still said 12 h).

## 0.6.1 - 2026-12-04

### Added
- `SPORT=splitboard`: long flat exits cost 1 terrain point per mile, between `snowboard` (2) and `ski` (0.5).

### Changed
- Sport-neutral wording: "descent aspects" and "descent quality" instead of "riding", and "stay on patrolled
  terrain" in the inbounds fallback.

## 0.6.0 - 2026-12-04

### Added
- `SPORT=snowboard|ski` setting (default `snowboard`). With `ski`, long flat exits cost 0.5 terrain points per mile
  instead of 2, so zones like Brainard Lake score higher for skiers.

### Changed
- `rank`, `notify` and `plan` auto-sync when the cached forecast is older than 1 h (was 12 h). The stale-data
  flag still fires at 12 h.
- Home location is optional: with `HOME_LAT`/`HOME_LON` unset every zone is used instead of a radius around a
  built-in default. Set them to get the `MAX_RADIUS_MI` filter back. Blank values in `.env` are ignored.
- `trip` compares regions against your home region (`DEFAULT_REGION`, else the region nearest home) instead of
  always `front-range`, and skips the callout when neither is set.
- `plan` briefings no longer include the hardcoded rental, puck and packing checklists, and the check-in text
  leaves out the `Vehicle:` line when `VEHICLE_INFO` is unset.

## 0.5.0 - 2026-12-04

### Added
- Weekend mode: `rank` and `notify` with no day cover Saturday and Sunday (stacked tables, one Telegram message
  grouped by day). `--date YYYY-MM-DD` runs a single day.
- Sunday CAIC carry-forward: when no rating covers Sunday yet, the latest unexpired rating is shown as `(est)`.
- Tactical notes in the `plan` briefing (partial/full Plan A wind loading, freezing level above Plan A) and a
  one-line `local_beta` for each verified Front Range zone.
- Resort boundary gate zones (Loveland, A-Basin, Winter Park, Vail): one Plan A pin and no Plan B; "Stay inbounds"
  (flat -4) whenever Plan A is suppressed. Left out of rankings unless `--gates` (`rank`, `notify`, `watch`, `trip`).
- `powline watch`: weekend Telegram alarm for verified zones on a powder dump (`--threshold-in`, default 6") or a
  post-storm green light (CAIC Considerable+ ~20 h ago, Low/Moderate now, 72 h SWE >= 0.5"). Silent otherwise;
  each alert is sent once.
- `powline trip`: multi-day road trip across all six regions (default: coming Fri-Sun), with a callout when a region
  beats the Front Range by 8+ points. Days past the 7-day forecast are skipped.
- Spring corn calculator: on freeze-thaw days the briefing's tactical notes give a per-aspect softening window,
  never starting at or after the zone's turnaround.

### Changed
- `powline log` is now `log <zone> --quality 1-10 [--date] [--plan A|B|INBOUNDS] [--notes]` plus `log --list`,
  stored in `tour_logs` with that day's model score and telemetry. The old prompt-driven log and its Obsidian note
  append are gone; existing `trip_logs` rows are kept.
- `sync` deletes CAIC and forecast snapshots older than 7 days.

## 0.4.0 - 2026-12-04

### Added
- `rank` tags zones whose pins are not CalTopo-verified yet with `(unverified)` after the name.

### Fixed
- `rank` (and Telegram) now prints a red alert when every Plan A aspect is wind-loaded below slab-risk level;
  before, the loaded aspects were listed under "Safe aspect" with no warning outside the `plan` briefing.
- The Telegram card's `fcst` is now tour-day snowfall, the same figure as `rank`; it used to be snowfall from now
  to tour day 16:00 under the same label.

## 0.3.0 - 2026-12-04

### Added
- SNOTEL base depth in `rank`, the `plan` briefing and Telegram cards, with an early-season thin-base score
  penalty (up to -10 below a 24" base) and a thin-base flag.
- Tour-day forecast snowfall (`+N" fcst`), tour-day peak gust (`19G34 mph`), daytime high and freezing level.

### Changed
- `Zone` now has only `plan_a` and `plan_b` (no `trailhead`/`decision`); Plan A is the zone point for radius
  filtering, CAIC matching, SNOTEL lookup and weather. `.gpx` exports two waypoints and the check-in SMS names the
  active plan with its GPS.
- All 7 Front Range zones are CalTopo-verified with refreshed USGS EPQS elevations.
- README: a full guide to reading `rank` output (every column, the score formula, which time window each value
  covers, and what the tool does not know).

### Fixed
- SNOTEL 24/48/72h deltas are computed per field, so a depth-only latest day no longer blanks the SWE deltas.
- A SNOTEL sensor more than a day behind the station's newest reading is treated as dead (no deltas, no base),
  and new-snow density is skipped when the SWE and depth windows are offset.
- The SNOTEL station cache is invalidated when a zone's coordinates change.
- Tour-day wind uses the 06:00-16:00 window consistently in `rank`, `plan` and Telegram; a tour day beyond the
  forecast no longer breaks the wind display.

## 0.2.0 - 2026-12-03

### Added
- `rank`, `notify` and `plan` sync automatically when the cache is missing or older than 12 h; if the fetch
  fails they fall back to cached data and flag it as stale.
- `-r` as a short form of `--region`.
- `plan`: `--date` defaults to the coming Saturday and `--partner` is optional.

### Changed
- The day for `rank` and `notify` is a positional argument (`powline rank sunday`), defaulting to `saturday`.
- README rewritten with a quick start and corrected scoring, treeline and override details.

### Fixed
- README and systemd example used `notify saturday` / `--day`, which did not match the CLI.

## 0.1.0 - 2026-12-03

- Initial release: `sync`, `rank`, `outlook`, `plan`, `notify`, `log`; 18-zone Colorado catalog with region and
  home-radius filtering; CAIC, SNOTEL and Open-Meteo sources cached in DuckDB; scoring with CAIC safety overrides;
  Markdown/GPX briefings and HTML Telegram cards.
