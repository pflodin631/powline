from datetime import date, datetime, time
from pathlib import Path

import duckdb
import httpx
import typer
from rich.console import Console
from rich.table import Table

from . import briefing
from .config import Settings
from .db import DB
from .scoring import Assessment
from .service import (
    NoData,
    Outlook,
    assess_all,
    fetch_outlook,
    needs_sync,
    next_weekday,
    run_sync,
    trip_regions,
    trip_start,
    watch_triggers,
    weekend_dates,
)
from .sources import FORECAST_DAYS, now_local
from .zones import BY_SLUG, REGIONS, Zone, nearest_region, select_zones

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Colorado backcountry ski and snowboard briefings.")
console = Console()
REGION = typer.Option(None, "--region", "-r", help="Region slug (see REGIONS), overrides the home radius")
ALL = typer.Option(False, "--all", help="Every zone in the catalog, ignoring home radius and region")
DAY = typer.Argument(None, help="Weekday name (default: the coming weekend, Saturday + Sunday)")
DATE = typer.Option(None, "--date", help="YYYY-MM-DD, MM/DD/YYYY or MM/DD, a single day (overrides DAY)")
GATES = typer.Option(False, "--gates", help="Include resort boundary gate zones (excluded by default)")
err = Console(stderr=True)


def _db() -> DB:
    try:
        return DB(Settings().db_path)
    except duckdb.IOException:
        err.print("Database busy (another powline process is running), try again.")
        raise typer.Exit(1) from None


def _zones(region: str | None, everything: bool, gates: bool = False) -> tuple[Zone, ...]:
    s = Settings()
    region = region or s.default_region
    if region and not everything and region not in REGIONS:
        raise typer.BadParameter(f"unknown region; choose from {', '.join(REGIONS)}")
    zs = select_zones(s.home_lat, s.home_lon, s.max_radius_mi, region, everything, gates=gates)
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
    """YYYY-MM-DD, MM/DD/YYYY, or MM/DD (the year that puts it nearest today, so 01/03 in December is next January)."""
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
        raise typer.BadParameter("use YYYY-MM-DD, MM/DD/YYYY or MM/DD") from None


def _ymd(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:  # e.g. 02/29 in a non-leap year
        return None


def _days(day: str | None, date_: str | None) -> list[date]:
    return [_iso(date_)] if date_ else [_day(day)] if day else weekend_dates(now_local().date())


def _sync(db: DB, zs: tuple[Zone, ...], quiet: bool = False) -> None:
    import asyncio

    async def go() -> list[str]:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            return await run_sync(db, client, now_local(), zs)

    for line in asyncio.run(go()):
        if not quiet:
            console.print(line)


@app.command()
def sync(region: str | None = REGION, all_: bool = ALL) -> None:
    """Fetch CAIC, SNOTEL and Open-Meteo data into DuckDB."""
    zs, db = _zones(region, all_), _db()
    try:
        _sync(db, zs)
    except (httpx.HTTPError, ValueError) as e:
        console.print(f"[red]sync failed:[/red] {e}")
        raise typer.Exit(1) from None


def _rows(days: list[date], zones: tuple[Zone, ...]) -> list[list[Assessment]]:
    db = _db()
    if needs_sync(db, now_local(), zones):
        console.print("Cache missing or stale: syncing first...", style="dim")
        try:
            _sync(db, zones)
        except (httpx.HTTPError, ValueError) as e:
            err.print(f"[yellow]Auto-sync failed ({e}); using cached data if any.[/yellow]")
    try:
        return [assess_all(db, d, now_local(), zones, Settings().sport) for d in days]
    except NoData as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from None


@app.command()
def rank(
    day: str | None = DAY, date_: str | None = DATE, region: str | None = REGION, all_: bool = ALL, gates: bool = GATES
) -> None:
    """Rank all zones for the weekend, a weekday or a date."""
    days = _days(day, date_)
    for tour, rows in zip(days, _rows(days, _zones(region, all_, gates)), strict=True):
        _rank_table(tour, rows)


def _rank_table(tour: date, rows: list[Assessment]) -> None:
    t = Table(title=f"Colorado zones: {tour:%A %Y-%m-%d}")
    for col in ("Zone", "Score", "CAIC", "Base (72h SWE / depth)", "Ridge wind", "Safe aspect / band (ft)", "Plan"):
        t.add_column(col)
    for a in rows:
        t.add_row(
            a.zone.name + ("" if a.zone.verified else " [yellow](unverified)[/yellow]"),
            f"{a.score:.0f}",
            a.danger_label,
            briefing.snow_text(a) + (f" [cyan]{x}[/cyan]" if (x := briefing.fcst_text(a)) else ""),
            briefing.wind_text(a) + (" [red]SLAB[/red]" if a.storm.slab_risk else ""),
            "-"
            if not a.safe_aspects
            else f"{'/'.join(a.safe_aspects)} {briefing.ft(a.band_m[0]):,}-{briefing.ft(a.band_m[1]):,}",
            a.line_label,
        )
    console.print(t)
    for line in briefing.alert_lines(rows):
        console.print(line, style="bold red")


@app.command()
def plan(
    zone_slug: str,
    date_: str | None = typer.Option(None, "--date", help="YYYY-MM-DD, MM/DD/YYYY or MM/DD (default: coming Saturday)"),
    partner: str = typer.Option("", "--partner", help="Touring partner's name (optional)"),
) -> None:
    """Write the Markdown briefing (.md) and GPX waypoints for a zone."""
    if zone_slug not in BY_SLUG:
        raise typer.BadParameter(f"unknown zone; choose from {', '.join(BY_SLUG)}")
    tour, s = _iso(date_) if date_ else _day("saturday"), Settings()
    a = _rows([tour], (BY_SLUG[zone_slug],))[0][0]
    out = Path(s.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{tour}-{zone_slug}.md").write_text(briefing.markdown(a, tour, partner, s))
    (out / f"{tour}-{zone_slug}.gpx").write_text(briefing.gpx(a, tour))
    console.print(briefing.summary(a, tour), markup=False, highlight=False, soft_wrap=True)
    console.print(f"\nWrote {out}/{tour}-{zone_slug}.md and .gpx")
    if not a.zone.verified:
        console.print("Unverified zone: check the .gpx pins on CalTopo before touring.", style="yellow")
    for line in briefing.alert_lines([a]):
        console.print(line, style="bold red")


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
    day: str | None = DAY, date_: str | None = DATE, region: str | None = REGION, all_: bool = ALL, gates: bool = GATES
) -> None:
    """Send the briefing to Telegram (if configured): the whole weekend in one message by default."""
    days = _days(day, date_)
    text = briefing.telegram_text(list(zip(days, _rows(days, _zones(region, all_, gates)), strict=True)))
    sent = _send(text)
    console.print("Sent to Telegram." if sent else "Telegram not configured; message was:\n" + briefing.plain(text))


@app.command()
def outlook(region: str | None = REGION, all_: bool = ALL) -> None:
    """10-day snow/gust totals per zone (no scores or plans: CAIC only covers 24-48h)."""
    import asyncio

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
        z for z in select_zones(s.home_lat, s.home_lon, s.max_radius_mi, everything=all_, gates=gates) if z.verified
    )
    if not zs:  # cron would otherwise exit 0 and never alert
        err.print(f"No zones within {s.max_radius_mi:.0f} mi of home; use --all.")
        raise typer.Exit(1)
    db, now = _db(), now_local()
    if not no_sync:
        try:
            _sync(db, zs, quiet=True)
        except (httpx.HTTPError, ValueError) as e:
            err.print(f"[yellow]Sync failed ({e}); using cached data if any.[/yellow]")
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


def _n(x: object, f: str = "{:.0f}") -> str:
    return "-" if x is None else f.format(x)


@app.command()
def log(
    zone_slug: str | None = typer.Argument(None, help="Zone slug (omit with --list)"),
    quality: int | None = typer.Option(None, "--quality", min=1, max=10, help="Actual snow quality 1-10"),
    date_: str | None = typer.Option(None, "--date", help="YYYY-MM-DD, MM/DD/YYYY or MM/DD (default: today)"),
    plan_: str = typer.Option("A", "--plan", help="A, B or INBOUNDS"),
    notes: str = typer.Option("", "--notes"),
    list_: bool = typer.Option(False, "--list", help="Compare logged quality with predicted scores"),
) -> None:
    """Record field conditions next to the cached model score, or list them."""
    db = _db()
    if list_:
        t = Table(title="Field log: actual vs predicted")
        for col in ("Date", "Zone", "Plan", "Quality", "Predicted", "CAIC", 'Base"', '72h SWE"', "Wind", "Notes"):
            t.add_column(col)
        for r in db.tour_logs():
            name = BY_SLUG[str(r["zone_slug"])].name if r["zone_slug"] in BY_SLUG else str(r["zone_slug"])
            t.add_row(
                str(r["tour_date"]), name, str(r["plan_ridden"]), f"{r['snow_quality']}/10",
                _n(r["predicted_score"]), _n(r["caic_level"]), _n(r["base_depth_in"]),
                _n(r["swe_72h_in"], "{:+.1f}"), _n(r["day_wind_mph"]), str(r["notes"]),
            )  # fmt: skip
        console.print(t)
        return
    if zone_slug not in BY_SLUG:
        raise typer.BadParameter(f"unknown zone; choose from {', '.join(BY_SLUG)}")
    if quality is None:
        raise typer.BadParameter("--quality 1-10 is required")
    if (plan_ := plan_.upper()) not in ("A", "B", "INBOUNDS"):
        raise typer.BadParameter("--plan must be A, B or INBOUNDS")
    tour = _iso(date_) if date_ else now_local().date()
    # shortcut: scores from the latest cache as of tour-day noon (a newer CAIC/SNOTEL sync leaks in);
    # store per-day snapshots if calibration needs exact history
    now = min(now_local(), datetime.combine(tour, time(12)))
    try:  # cache only: no network, NULL telemetry when that day was never synced
        a: Assessment | None = assess_all(db, tour, now, (BY_SLUG[zone_slug],), Settings().sport)[0]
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
    days: int = typer.Option(3, "--days", min=1, max=7, help="Days in the window (forecast covers 7)"),
    start: str | None = typer.Option(
        None, "--start", help="YYYY-MM-DD, MM/DD/YYYY or MM/DD (default: the coming Friday)"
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
    regions = trip_regions(list(zip(window, _rows(window, _zones(None, True, gates)), strict=True)))
    t = Table(title=f"Road trip: {window[0]:%a %m-%d} to {window[-1]:%a %m-%d}")
    for col in ("Region", "Avg score", "Peak zone", "Peak day", "Cum. fcst snow"):
        t.add_column(col)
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
