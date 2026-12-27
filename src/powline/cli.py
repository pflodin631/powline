import asyncio
import io
import re
import statistics
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

import duckdb
import httpx
import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.table import Table

from . import briefing
from .config import Settings
from .db import DB
from .resorts import Resort, ResortAssessment, assess_resorts, resorts_need_sync, select_resorts, sync_resorts
from .scoring import NO_TOUR, NO_TOUR_NO_B, NO_TOUR_NO_RATING, NO_UNLOADED, Assessment
from .service import (
    NoData,
    Outlook,
    assess_all,
    fetch_outlook,
    needs_sync,
    next_weekday,
    run_sync,
    span_dates,
    trip_regions,
    trip_start,
    watch_triggers,
    week_dates,
    weekend_dates,
)
from .sources import FORECAST_DAYS, fetch_stations, haversine_km, measure_spot, nearest_station, now_local
from .zones import Spot, Zone, all_zones, nearest_region, select_zones, zone_toml, zones_file

# Windows pipes and redirects default to a legacy code page that cannot encode ⚠, ° or box characters.
for _stream in (sys.stdout, sys.stderr):
    if isinstance(_stream, io.TextIOWrapper):
        _stream.reconfigure(encoding="utf-8")

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Colorado backcountry ski and snowboard briefings.")
console = Console()
REGION = typer.Option(None, "--region", "-r", help="Region slug, overrides the home radius")
ALL = typer.Option(False, "--all", help="Every zone in the catalog, ignoring home radius and region")
DAY = typer.Argument(None, help="Weekday name (default: the coming weekend, Saturday + Sunday)")
DATE = typer.Option(None, "--date", help="YYYY-MM-DD, MM/DD/YYYY, MM/DD or MM-DD, a single day (overrides DAY)")
WEEK = typer.Option(None, "--week", help="Whole week (Mon-Sun): 'this', 'next', or any date to get the week around it")
FROM = typer.Option(None, "--from", help="Start of a date range (same formats as --date); needs --to")
TO = typer.Option(None, "--to", help="End of a date range, inclusive; needs --from")
GATES = typer.Option(False, "--gates", help="Include resort boundary gate zones (excluded by default)")
err = Console(stderr=True)


def _db() -> DB:
    try:
        return DB(Settings().db_path)
    except duckdb.IOException:
        err.print("Database busy (another powline process is running), try again.")
        raise typer.Exit(1) from None


def _catalog() -> tuple[Zone, ...]:
    """Built-in zones plus the user's zones.toml; a broken file is a clean error, not a traceback."""
    try:
        return all_zones()
    except ValueError as e:
        err.print(f"Bad custom zones file: {e}", markup=False)
        raise typer.Exit(1) from None


def _zone(slug: str) -> Zone:
    by = {z.slug: z for z in _catalog()}
    if slug not in by:
        raise typer.BadParameter(f"unknown zone; choose from {', '.join(by)}")
    return by[slug]


def _zones(region: str | None, everything: bool, gates: bool = False) -> tuple[Zone, ...]:
    s, cat = Settings(), _catalog()
    region = region or s.default_region
    if region and not everything and region not in (regions := sorted({z.region for z in cat})):
        raise typer.BadParameter(f"unknown region; choose from {', '.join(regions)}")
    zs = select_zones(s.home_lat, s.home_lon, s.max_radius_mi, region, everything, cat, gates)
    if not zs:
        err.print(f"No zones within {s.max_radius_mi:.0f} mi of home; use --region <slug> or --all.")
        raise typer.Exit(1)
    return zs


def _day(day: str) -> date:
    try:
        return next_weekday(day, now_local().date())
    except ValueError as e:
        raise typer.BadParameter(str(e)) from None


def _iso(value: str) -> date:
    """YYYY-MM-DD, MM/DD/YYYY, MM/DD or MM-DD.

    A bare MM/DD takes the year that puts it nearest today, so 01/03 in December is next January.
    """
    if value.count("-") == 1:  # MM-DD; YYYY-MM-DD has two dashes
        value = value.replace("-", "/")
    try:
        if "/" not in value:
            return date.fromisoformat(value)
        m, d, *y = map(int, value.split("/"))
        if len(y) > 1 or (y and y[0] < 1000):  # reject MM/DD/YY: century is ambiguous
            raise ValueError
        if y:
            return date(y[0], m, d)
        today = now_local().date()
        return min((x for k in range(-4, 5) if (x := _ymd(today.year + k, m, d))), key=lambda x: abs(x - today))
    except ValueError:
        raise typer.BadParameter("use YYYY-MM-DD, MM/DD/YYYY, MM/DD or MM-DD") from None


def _ymd(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:  # e.g. 02/29 in a non-leap year
        return None


def _days(
    day: str | None, date_: str | None, week: str | None = None, from_: str | None = None, to: str | None = None
) -> list[date]:
    if bool(from_) != bool(to):
        raise typer.BadParameter("--from and --to go together")
    if sum(map(bool, (day, date_, week, from_))) > 1:
        raise typer.BadParameter("use only one of DAY, --date, --week, --from/--to")
    today = now_local().date()
    if from_ and to:
        a, b = _iso(from_), _iso(to)
        if b < a:
            raise typer.BadParameter("--to is before --from")
        days = span_dates(a, b)
    elif week:
        anchor = {"this": today, "next": today + timedelta(days=7)}.get(week.lower()) or _iso(week)
        days = week_dates(anchor)
    else:
        return [_iso(date_)] if date_ else [_day(day)] if day else weekend_dates(today)
    last = today + timedelta(days=FORECAST_DAYS - 1)  # no forecast outside today..last
    if not (kept := [d for d in days if today <= d <= last]):
        raise typer.BadParameter(f"nothing to show: forecasts only cover {today} to {last}")
    if kept != days:
        err.print(f"Showing {kept[0]} to {kept[-1]}: forecasts only cover {today} to {last}.", style="dim")
    return kept


def _sync(db: DB, zs: tuple[Zone, ...], quiet: bool = False) -> list[str]:
    """Sync and return the sources that failed (their cached data, if any, stays in use)."""

    async def go() -> tuple[list[str], list[str]]:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            return await run_sync(db, client, now_local(), zs)

    log, failed = asyncio.run(go())
    for line in log:
        if not quiet:
            console.print(line)
    return failed


def _sync_banner(failed: list[str]) -> None:
    """Loudly list data that could not be refreshed (cached values, if any, are being used)."""
    if failed:
        err.print(
            "!!! DATA NOT UP TO DATE: these sources failed to sync, showing cached data where any !!!",
            style="bold white on red",
        )
        for f in failed:
            err.print(f"  !!! {escape(f)}", style="bold red")


@app.command()
def sync(region: str | None = REGION, all_: bool = ALL) -> None:
    """Fetch CAIC, SNOTEL and Open-Meteo data into DuckDB."""
    zs, db = _zones(region, all_, gates=all_), _db()  # --all means the whole catalog, gates included
    if failed := _sync(db, zs):
        _sync_banner(failed)
        raise typer.Exit(1)


def _rows(days: list[date], zones: tuple[Zone, ...]) -> tuple[list[list[Assessment]], list[str]]:
    """Assessments per day, plus the sources that failed to refresh."""
    db, failed = _db(), []
    if needs_sync(db, now_local(), zones):
        console.print("Cache missing or stale: syncing first...", style="dim")
        failed = _sync(db, zones)
    try:
        return [assess_all(db, d, now_local(), zones, Settings().sport) for d in days], failed
    except NoData as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from None


@app.command()
def rank(
    day: str | None = DAY,
    date_: str | None = DATE,
    week: str | None = WEEK,
    from_: str | None = FROM,
    to: str | None = TO,
    region: str | None = REGION,
    all_: bool = ALL,
    gates: bool = GATES,
) -> None:
    """Rank all zones for the weekend, a weekday, a date, a whole week or a date range."""
    days = _days(day, date_, week, from_, to)
    rows, failed = _rows(days, _zones(region, all_, gates))
    for tour, r in zip(days, rows, strict=True):
        _rank_table(tour, r)
    _sync_banner(failed)


def _rank_table(tour: date, rows: list[Assessment]) -> None:
    t = Table(title=f"Colorado zones: {tour:%A %Y-%m-%d}")
    for col in ("Zone", "Score", "CAIC", "Base (72h SWE / depth)", "Ridge wind", "Safe aspect / band (ft)", "Plan"):
        t.add_column(col, no_wrap=True)
    for a in rows:
        t.add_row(
            escape(a.zone.name)
            + (" [dim](custom)[/dim]" if a.zone.custom else "")
            + ("" if a.zone.verified else " [yellow](unverified)[/yellow]"),
            f"{a.score:.0f}",
            a.danger_label,
            briefing.snow_text(a)
            + (f" [cyan]{x.removesuffix(' fcst')}[/cyan]" if (x := briefing.fcst_text(a)) else ""),
            briefing.wind_text(a) + (" [red]SLAB[/red]" if a.storm.slab_risk else ""),
            "-"
            if not a.safe_aspects
            else ("[yellow]{}*[/yellow]" if NO_UNLOADED in a.flags else "{}").format("/".join(a.safe_aspects))
            + f" {briefing.ft(a.band_m[0]):,}-{briefing.ft(a.band_m[1]):,}",
            {
                NO_TOUR: "NO TOUR (High/Extreme)",
                NO_TOUR_NO_RATING: "NO TOUR (no rating)",
                NO_TOUR_NO_B: "NO TOUR (no Plan B)",
            }.get(a.line_label, a.line_label),
        )
    console.print(t)
    for line in briefing.alert_lines(rows):
        console.print(line.replace("wind-loaded:", "wind-loaded (*):"), style="bold red")


@app.command("rank-all")
def rank_all(
    day: str | None = DAY,
    date_: str | None = DATE,
    week: str | None = WEEK,
    from_: str | None = FROM,
    to: str | None = TO,
    region: str | None = REGION,
    all_: bool = ALL,
    gates: bool = GATES,
) -> None:
    """Rank resorts and backcountry zones together by score (resort gate zones only with --gates)."""
    days = _days(day, date_, week, from_, to)
    zrows, zfail = _rows(days, _zones(region, all_, gates))
    rs = select_resorts(all_regions=all_)
    rrows, rfail = _resort_rows(rs, days)
    for tour, zs, rr in zip(days, zrows, rrows, strict=True):
        t = Table(title=f"Resorts + backcountry: {tour:%A %Y-%m-%d}")
        for col in ("Spot", "Type", "Score", "CAIC", "Base", "24h Fcst", "Wind", "Plan / Status"):
            t.add_column(col, no_wrap=True)
        z_ = [(a.score, a.zone.name, "Backcountry", a.danger_label, a.base_depth_in, a.forecast_snow_in,
               a.day_peak_mph, a.line_label) for a in zs]  # fmt: skip
        r_ = [(a.score, a.resort.name, "Resort", "-", a.base_in, a.fcst24_in, a.peak_wind_mph, a.status) for a in rr]
        for score, name, kind, caic, base, fc, wind, plan in sorted(z_ + r_, key=lambda x: x[0], reverse=True):
            t.add_row(escape(name), kind, f"{score:.0f}", caic, f'{_n(base)}"', f'{_n(fc, "{:.1f}")}"',
                      "-" if wind is None else f"{wind:.0f} mph", plan)  # fmt: skip
        console.print(t)
    _sync_banner(zfail + rfail)


@app.command()
def plan(
    zone_slug: str,
    date_: str | None = typer.Option(
        None, "--date", help="YYYY-MM-DD, MM/DD/YYYY, MM/DD or MM-DD (default: coming Saturday)"
    ),
    partner: str = typer.Option("", "--partner", help="Touring partner's name (optional)"),
) -> None:
    """Write the Markdown briefing (.md) and GPX waypoints for a zone."""
    zone = _zone(zone_slug)
    tour, s = _iso(date_) if date_ else _day("saturday"), Settings()
    rows, failed = _rows([tour], (zone,))
    a = rows[0][0]
    out = Path(s.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{tour}-{zone_slug}.md").write_text(briefing.markdown(a, tour, partner, s), encoding="utf-8")
    (out / f"{tour}-{zone_slug}.gpx").write_text(briefing.gpx(a, tour), encoding="utf-8")
    console.print(briefing.summary(a, tour), markup=False, highlight=False, soft_wrap=True)
    console.print(f"\nWrote {out}/{tour}-{zone_slug}.md and .gpx")
    if not a.zone.verified:
        console.print("Unverified zone: check the .gpx pins on CalTopo before touring.", style="yellow")
    for line in briefing.alert_lines([a]):
        console.print(line, style="bold red")
    _sync_banner(failed)


@app.command()
def export(
    zone_slug: str | None = typer.Argument(None, help="Zone slug (or use --all)"),
    all_: bool = typer.Option(False, "--all", help="Every zone, resort gates included"),
) -> None:
    """Write Plan A / Plan B / recon pins as one GPX file (import into CalTopo, Garmin, etc.)."""
    if bool(zone_slug) == all_:
        raise typer.BadParameter("give a zone slug or --all")
    zones = _catalog() if all_ else (_zone(zone_slug or ""),)
    out = Path(Settings().output_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"powline-{'all' if all_ else zone_slug}.gpx"
    path.write_text(briefing.export_gpx(zones), encoding="utf-8")
    console.print(f"Wrote {path} ({len(zones)} zone{'s' * (len(zones) != 1)})")


def _send(text: str) -> bool:
    try:
        return briefing.send_telegram(Settings(), text)
    except (httpx.HTTPStatusError, httpx.RequestError) as e:
        # Never print str(e): httpx embeds the request URL, which contains the bot token.
        status = f"HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else "network error"
        err.print(f"Telegram failed: {status}")
        raise typer.Exit(1) from None


@app.command()
def notify(
    day: str | None = DAY,
    date_: str | None = DATE,
    week: str | None = WEEK,
    from_: str | None = FROM,
    to: str | None = TO,
    region: str | None = REGION,
    all_: bool = ALL,
    gates: bool = GATES,
) -> None:
    """Send the briefing to Telegram (if configured): the whole weekend in one message by default."""
    days = _days(day, date_, week, from_, to)
    rows, failed = _rows(days, _zones(region, all_, gates))
    text = briefing.telegram_text(list(zip(days, rows, strict=True)))
    if failed:  # the phone message must not look fresh
        text += "\n\n<b>DATA NOT UP TO DATE</b>: " + briefing._e("; ".join(failed))
    _sync_banner(failed)
    sent = _send(text)
    console.print("Sent to Telegram." if sent else "Telegram not configured; message was:\n" + briefing.plain(text))


@app.command()
def outlook(region: str | None = REGION, all_: bool = ALL) -> None:
    """10-day snow/gust totals per zone (no scores or plans: CAIC only covers 24-48h)."""
    zs = _zones(region, all_)

    async def go() -> list[Outlook]:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            return await fetch_outlook(client, now_local(), zs)

    try:
        rows = asyncio.run(go())
    except (httpx.HTTPError, ValueError) as e:
        console.print(f"[red]outlook failed:[/red] {e}")
        raise typer.Exit(1) from None
    t = Table(title="Snow outlook (forecast only: no CAIC rating, no scoring)")
    for col in ("Zone", "Next 5d snow", "Days 5-10 snow", "Peak gust 5d", "Peak gust 5-10d"):
        t.add_column(col, justify="left" if col == "Zone" else "right")
    for o in rows:
        big = " [bold cyan]*[/bold cyan]" if o.snow_d5_10 >= 6 else ""
        t.add_row(
            o.zone, f'{o.snow_5d:.1f}"', f'{o.snow_d5_10:.1f}"{big}', f"{o.gust_5d:.0f} mph", f"{o.gust_d5_10:.0f} mph"
        )
    console.print(t)
    console.print('* = 6"+ in days 5-10: watch for a storm window. Re-check CAIC once it is within 48h.')


@app.command()
def watch(
    threshold_in: float = typer.Option(6.0, "--threshold-in", help="Tour-day forecast snow that fires a powder alarm"),
    no_sync: bool = typer.Option(False, "--no-sync", help="Use the cache only"),
    all_: bool = ALL,
    gates: bool = GATES,
) -> None:
    """Telegram alarm for the weekend: powder dump or post-storm green light. Silent when nothing new fires.
    Watches zones within MAX_RADIUS_MI of home unless --all."""
    s = Settings()
    zs = tuple(
        z
        for z in select_zones(s.home_lat, s.home_lon, s.max_radius_mi, everything=all_, zones=_catalog(), gates=gates)
        if z.verified
    )
    if not zs:  # cron would otherwise exit 0 and never alert
        err.print(f"No zones within {s.max_radius_mi:.0f} mi of home; use --all.")
        raise typer.Exit(1)
    db, now = _db(), now_local()
    if not no_sync:
        _sync_banner(_sync(db, zs, quiet=True))  # stderr: cron mails it
    try:
        hits = watch_triggers(db, weekend_dates(now.date()), now, zs, threshold_in, s.sport)
    except NoData as e:
        err.print(str(e))
        raise typer.Exit(1) from None
    if not hits:
        return
    lines = ["<b>powline watch</b>"]
    for tour, a, trigger, why in hits:
        label = "Powder dump" if trigger == "powder" else "Post-storm green light"
        lines.append(f"<b>{tour:%a %m-%d}</b> {briefing._e(a.zone.name)}: {label} ({briefing._e(why)})")
    text = "\n".join(lines)
    if not _send(text):
        console.print("Telegram not configured; alert was:\n" + briefing.plain(text))
        return  # not recorded: it fires again once Telegram is set up
    for tour, a, trigger, _ in hits:
        db.record_alert(tour, a.zone.slug, trigger, now)
    console.print(f"Sent {len(hits)} alert(s) to Telegram.")


def _resort_days(date_: str | None, days: int) -> list[date]:
    today = now_local().date()
    if date_:
        first = _iso(date_)
    elif today.weekday() in (3, 4):  # Thu/Fri: plan the weekend
        first = next_weekday("saturday", today)
    else:
        first = today
    last = today + timedelta(days=FORECAST_DAYS - 1)
    if not (window := [d for d in span_dates(first, first + timedelta(days=days - 1)) if today <= d <= last]):
        raise typer.BadParameter(f"nothing to show: forecasts only cover {today} to {last}")
    return window


def _resort_rows(
    rs: list[Resort], window: list[date], no_sync: bool = False
) -> tuple[list[list[ResortAssessment]], list[str]]:
    """Resort assessments per day, syncing first when the cache is stale; also returns failed sources."""
    db, now, failed = _db(), now_local(), []
    if not no_sync and resorts_need_sync(db, now, rs):
        console.print("Cache missing or stale: syncing first...", style="dim")

        async def go() -> tuple[list[str], list[str]]:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
                return await sync_resorts(db, client, now, rs)

        failed = asyncio.run(go())[1]
    try:
        return [assess_resorts(db, rs, d, now) for d in window], failed
    except NoData as e:
        _sync_banner(failed)
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from None


@app.command()
def resorts(
    region: str | None = typer.Option(None, "--region", "-r", help="front-range, central, northern or san-juan"),
    all_: bool = typer.Option(False, "--all", help="Every Colorado resort"),
    pass_: str | None = typer.Option(None, "--pass", help="ikon, epic or independent"),
    date_: str | None = DATE,
    days: int = typer.Option(2, "--days", min=1, max=FORECAST_DAYS, help="Days to show from the first day"),
    no_sync: bool = typer.Option(False, "--no-sync", help="Use the cache only"),
) -> None:
    """Inbounds powder scores for Colorado resorts (default region: POWLINE_RESORT_REGION, else front-range)."""
    rs = select_resorts(region, all_regions=all_, pass_filter=pass_)
    if not rs:
        err.print("No resorts match those filters.")
        raise typer.Exit(1)
    window = _resort_days(date_, days)
    per_day, failed = _resort_rows(rs, window, no_sync)
    for d, rows in zip(window, per_day, strict=True):
        t = Table(title=f"Colorado resorts: {d:%A %Y-%m-%d}")
        cols = ["Resort", *(["Region"] if all_ else []), "Pass", "Score", "Base / Open", "72h SWE & Snow"]
        for col in (*cols, "24h / 48h Fcst", "Freezing lvl", "Upper Wind & Status"):
            t.add_column(col, no_wrap=True)
        for a in rows:
            r = a.resort
            wind = "-" if a.peak_wind_mph is None else f"{a.peak_wind_mph:.0f} mph"
            t.add_row(
                escape(r.name), *([r.region] if all_ else []), r.pass_type, f"{a.score:.0f}",
                f'{_n(a.base_in)}" / {_n(a.open_pct)}%' if a.open_pct is not None else f'{_n(a.base_in)}" / -',
                f'{_n(a.swe72_in, "{:+.1f}")}" / {_n(a.snow72_in)}"',
                f'{_n(a.fcst24_in, "{:.1f}")}" / {_n(a.fcst48_in, "{:.1f}")}"',
                _n(a.freezing_level_ft, "{:,.0f} ft"),
                wind + (f" [red]{a.status}[/red]" if a.status == "WIND HOLD RISK" else f" {a.status}"),
            )  # fmt: skip
        console.print(t)
    scope = "all (statewide)" if all_ else f"{rs[0].region} (use --region <name> or --all for statewide)"
    shown = per_day[0]
    live = sum(a.live for a in shown)
    console.print(f"Region: {scope}", markup=False)
    console.print("SNOTEL: " + ", ".join(sorted({i for r in rs for i in r.snotel_ids})), markup=False)
    console.print(
        f"Lift/run counts: live from OnTheSnow for {live}/{len(shown)} resorts"
        if live
        else "Lift/run counts: unavailable, SNOTEL-only fallback",
        markup=False,
    )
    if len(shown) < len(rs):
        console.print(f"{len(rs) - len(shown)} resort(s) not shown: no cached forecast.", style="yellow")
    _sync_banner(failed)


def _n(x: object, f: str = "{:.0f}") -> str:
    return "-" if x is None else f.format(x)


@app.command()
def log(
    zone_slug: str | None = typer.Argument(None, help="Zone slug (omit with --list)"),
    quality: int | None = typer.Option(None, "--quality", min=1, max=10, help="Actual snow quality 1-10"),
    date_: str | None = typer.Option(None, "--date", help="YYYY-MM-DD, MM/DD/YYYY, MM/DD or MM-DD (default: today)"),
    plan_: str = typer.Option("A", "--plan", help="A, B, INBOUNDS or RECON"),
    notes: str = typer.Option("", "--notes"),
    list_: bool = typer.Option(False, "--list", help="Compare logged quality with predicted scores"),
) -> None:
    """Record field conditions next to the cached model score, or list them."""
    db = _db()
    if list_:
        t = Table(title="Field log: actual vs predicted")
        for col in ("Date", "Zone", "Plan", "Quality", "Predicted", "CAIC", 'Base"', '72h SWE"', "Wind", "Notes"):
            t.add_column(col, no_wrap=True)
        names = {z.slug: z.name for z in _catalog()}
        for r in db.tour_logs():
            name = names.get(str(r["zone_slug"]), str(r["zone_slug"]))
            t.add_row(
                str(r["tour_date"]), name, str(r["plan_ridden"]), f"{r['snow_quality']}/10",
                _n(r["predicted_score"]), _n(r["caic_level"]), _n(r["base_depth_in"]),
                _n(r["swe_72h_in"], "{:+.1f}"), _n(r["day_wind_mph"]), str(r["notes"]),
            )  # fmt: skip
        console.print(t)
        return
    zone = _zone(zone_slug or "")
    if quality is None:
        raise typer.BadParameter("--quality 1-10 is required")
    if (plan_ := plan_.upper()) not in ("A", "B", "INBOUNDS", "RECON"):
        raise typer.BadParameter("--plan must be A, B, INBOUNDS or RECON")
    tour = _iso(date_) if date_ else now_local().date()
    # shortcut: scores from the latest cache as of tour-day noon (a newer CAIC/SNOTEL sync leaks in);
    # store per-day snapshots if calibration needs exact history
    now = min(now_local(), datetime.combine(tour, time(12)))
    try:  # cache only: no network, NULL telemetry when that day was never synced
        a: Assessment | None = assess_all(db, tour, now, (zone,), Settings().sport)[0]
    except NoData:
        a = None
    db.save_tour_log(
        {
            "logged_at": now,
            "tour_date": tour,
            "zone_slug": zone_slug,
            "plan_ridden": plan_,
            "snow_quality": quality,
            "notes": notes,
            "predicted_score": a.score if a else None,
            "caic_level": a.caic.danger_level if a and a.caic else None,
            "base_depth_in": a.base_depth_in if a else None,
            "swe_72h_in": a.tel.swe[2] if a and a.tel else None,
            "day_wind_mph": a.storm.day_wind_mph if a else None,
            "forecast_snow_in": a.forecast_snow_in if a else None,
        }
    )
    console.print(
        f"Logged {zone_slug} {tour}: quality {quality}/10" + (f", model {a.score:.0f}" if a else ", no cache")
    )


@app.command()
def trip(
    days: int = typer.Option(
        3, "--days", min=1, max=FORECAST_DAYS, help=f"Days in the window (forecast covers {FORECAST_DAYS})"
    ),
    start: str | None = typer.Option(
        None, "--start", help="YYYY-MM-DD, MM/DD/YYYY, MM/DD or MM-DD (default: the coming Friday)"
    ),
    gates: bool = GATES,
) -> None:
    """Multi-day road trip: which region wins the storm track."""
    from datetime import timedelta

    today = now_local().date()
    first = _iso(start) if start else trip_start(today)
    last_fc = today + timedelta(days=FORECAST_DAYS - 1)
    asked = [first + timedelta(days=i) for i in range(days)]
    window = [d for d in asked if today <= d <= last_fc]
    if not window:
        err.print(f"No forecast for {asked[0]} to {asked[-1]}: choose days from {today} to {last_fc}.")
        raise typer.Exit(1)
    if dropped := [d for d in asked if d not in window]:
        console.print(f"Outside the forecast, skipped: {', '.join(f'{d:%a %m-%d}' for d in dropped)}", style="yellow")
    rows, failed = _rows(window, _zones(None, True, gates))
    regions = trip_regions(list(zip(window, rows, strict=True)))
    t = Table(title=f"Road trip: {window[0]:%a %m-%d} to {window[-1]:%a %m-%d}")
    for col in ("Region", "Avg score", "Peak zone", "Peak day", "Cum. fcst snow"):
        t.add_column(col, no_wrap=True)
    for r in regions:
        t.add_row(
            r.region, f"{r.avg_score:.0f}", f"{r.peak.zone.name} ({r.peak.score:.0f})", f"{r.peak_day:%a %m-%d}",
            f'{r.snow_in:.1f}"',
        )  # fmt: skip
    console.print(t)
    s = Settings()
    base = s.default_region or nearest_region(s.home_lat, s.home_lon)
    home = next((r for r in regions if r.region == base), None)
    for r in regions:
        if home and r.region != home.region and r.avg_score - home.avg_score >= 8:
            console.print(
                f"Road trip: {r.region} beats {home.region} by {r.avg_score - home.avg_score:.0f} pts "
                f"(peak {r.peak.zone.name} {r.peak_day:%a})",
                style="bold green",
            )
    _sync_banner(failed)


def _latlon(value: str, what: str) -> tuple[float, float]:
    try:
        lat, lon = (float(x) for x in value.split(","))
    except ValueError:
        raise typer.BadParameter(f"{what}: use LAT,LON in decimal degrees, e.g. 39.80355,-105.79124") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise typer.BadParameter(f"{what}: {value} is not a LAT,LON pair (latitude first)")
    return lat, lon


def terrain_warnings(z: Zone) -> list[str]:
    """Checks on the measured pins, printed by `add` before it saves."""
    out: list[str] = []
    a, b = z.plan_a.slope_deg[1], z.plan_b
    if z.recon and a >= 30:
        out.append(f"Recon pin measures {a}°: 30° and steeper is avalanche terrain; recon pins belong on <30° ground.")
    elif not (z.recon or z.gate) and a < 28:
        out.append(
            f"Plan A measures {a}°, under 28°: use --recon for a conditions-only spot, or move the pin onto an "
            "orange 30°-34° pitch in CalTopo's Slope Angle Shading."
        )
    elif not (z.recon or z.gate) and a > 45:
        out.append(f"Plan A measures {a}°, over 45°: likely cliffs (purple in CalTopo's Slope Angle Shading).")
    if b and b.elev_m >= z.treeline_m:
        out.append(
            f"Plan B sits at {briefing.ft(b.elev_m):,} ft, at or above the {z.region} treeline "
            f"({briefing.ft(z.treeline_m):,} ft): move it down into the trees."
        )
    if b and b.slope_deg[1] >= 30:
        out.append(f"Plan B measures {b.slope_deg[1]}°: Plan B must stay under 30°.")
    return out


@app.command()
def add(
    name: str = typer.Option(..., "--name", prompt="Spot name", help="Display name; the slug is made from it"),
    plan_a: str = typer.Option(
        ..., "--plan-a", prompt="Plan A LAT,LON (the recon pin with --recon)", help="LAT,LON of the ≥30° line"
    ),
    plan_b: str | None = typer.Option(None, "--plan-b", help="LAT,LON of the <30° fallback below treeline"),
    region: str | None = typer.Option(None, "--region", "-r", help="Region slug (default: nearest zone's region)"),
    gate: bool = typer.Option(False, "--gate", help="Resort boundary gate: one pin at the gate, no Plan B"),
    recon: bool = typer.Option(False, "--recon", help="Conditions-only spot: one <30° pin, no Plan A/B advice"),
    approach_mi: float | None = typer.Option(None, "--approach-mi", min=0, help="Approach miles (default 1.0)"),
    flat_exit_mi: float | None = typer.Option(None, "--flat-exit-mi", min=0, help="Flat exit miles (default 0)"),
    beta: str | None = typer.Option(None, "--beta", help="One practical local note"),
) -> None:
    """Add your own spot to zones.toml, measuring elevation, slope and aspect with USGS EPQS.
    See `powline guide caltopo` for where to put the pins."""
    ask = sys.stdin.isatty()  # prompt for the optional values only in a terminal; scripts get the defaults
    if recon and gate:
        raise typer.BadParameter("--recon and --gate exclude each other")
    pins = [_latlon(plan_a, "--plan-a")]
    if plan_b is None and ask and not (recon or gate):
        plan_b = typer.prompt("Plan B LAT,LON (blank for none)", default="", show_default=False) or None
    if plan_b:
        if recon or gate:
            raise typer.BadParameter("--plan-b: recon and gate spots take one pin")
        pins.append(_latlon(plan_b, "--plan-b"))
    if "[" in name or "]" in name:  # Rich would read them as markup in the tables
        raise typer.BadParameter("--name: no square brackets")
    cat = _catalog()
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug or slug in {z.slug for z in cat}:
        raise typer.BadParameter(f"--name: slug {slug!r} is empty or taken; pick another name")
    near = nearest_region(*pins[0]) or "front-range"
    region = region or (typer.prompt("Region", default=near) if ask else near)
    if region not in (regions := sorted({z.region for z in cat})):
        raise typer.BadParameter(f"--region: choose from {', '.join(regions)}")
    if approach_mi is None:
        approach_mi = float(typer.prompt("Approach miles", default=1.0) if ask else 1.0)
    if flat_exit_mi is None:
        flat_exit_mi = float(typer.prompt("Flat exit miles", default=0.0) if ask else 0.0)
    if beta is None:
        beta = str(typer.prompt("One local note (blank for none)", default="", show_default=False) if ask else "")

    console.print("Measuring the pins with USGS EPQS (often 30-60 s)...", style="dim")

    async def go() -> tuple[list[Spot], str]:
        async with httpx.AsyncClient(timeout=60, follow_redirects=True) as c:
            spots = await asyncio.gather(*(measure_spot(c, name, lat, lon) for lat, lon in pins))
            try:
                st = nearest_station(await fetch_stations(c), *pins[0])
            except httpx.HTTPError:
                return spots, "SNOTEL lookup failed; sync picks the nearest station itself."
        if st is None:
            return spots, "No SNOTEL station within 40 km above 9,000 ft: base depth will show n/a."
        km = haversine_km(*pins[0], st.latitude, st.longitude)
        return spots, f"SNOTEL: {st.name} ({st.triplet}), {km * 0.621371:.1f} mi away; sync uses it automatically."

    try:
        spots, snotel = asyncio.run(go())
    except (httpx.HTTPError, ValueError) as e:
        err.print(f"Could not measure the pins: {e}", markup=False)
        raise typer.Exit(1) from None
    zone = Zone(
        slug=slug,
        name=name,
        region=region,
        summit_m=max(s.elev_m for s in spots),
        aspects=tuple(dict.fromkeys(x for s in spots for x in s.aspects)),
        plan_a=spots[0],
        plan_b=spots[1] if len(spots) > 1 else None,
        approach_mi=approach_mi,
        flat_exit_mi=flat_exit_mi,
        fall_line=6,  # catalog median; tune it in zones.toml
        sheltered_b=len(spots) > 1,
        turnaround="12:30",
        parking="",
        verified=True,  # the user placed these pins on CalTopo
        treeline_m=statistics.mode(z.treeline_m for z in cat if z.region == region),
        local_beta=beta,
        gate=gate,
        recon=recon,
    )
    for label, sp in (("Recon pin" if recon else "Plan A", zone.plan_a), ("Plan B", zone.plan_b)):
        if sp:
            console.print(f"{label}: {sp.aspects[0]}-facing, {sp.slope_deg[1]}°, {briefing.ft(sp.elev_m):,} ft")
    console.print(snotel, markup=False)
    warnings = terrain_warnings(zone)
    for w in warnings:
        console.print(f"⚠ {w}", style="yellow", markup=False)
    if warnings and not (ask and typer.confirm("Save anyway?", default=False)):  # scripts never save past a warning
        raise typer.Exit(1)
    path = zones_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    sep = "\n" if path.exists() and path.stat().st_size else ""
    with path.open("a", encoding="utf-8") as f:
        f.write(sep + zone_toml(zone))
    console.print(f"Saved {slug} to {path}. Next: powline plan {slug}", markup=False)


# shortcut: read from the source checkout (uv run); bundle it into the package if powline is ever installed as a wheel
CALTOPO_GUIDE = Path(__file__).resolve().parents[2] / "docs" / "caltopo-guide.md"


@app.command()
def guide(topic: str = typer.Argument(..., help="Guide to show: caltopo")) -> None:
    """Reference guides. caltopo: CalTopo setup and where to place Plan A, Plan B and recon pins for `powline add`."""
    if topic != "caltopo":
        raise typer.BadParameter("unknown guide; choose from: caltopo")
    console.print(Markdown(CALTOPO_GUIDE.read_text(encoding="utf-8")))
