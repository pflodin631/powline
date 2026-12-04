from datetime import date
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
from .service import NoData, Outlook, assess_all, fetch_outlook, needs_sync, next_weekday, run_sync, weekend_dates
from .sources import now_local
from .zones import BY_SLUG, REGIONS, Zone, select_zones

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Colorado backcountry snowboard briefings.")
console = Console()
REGION = typer.Option(None, "--region", "-r", help="Region slug (see REGIONS), overrides the home radius")
ALL = typer.Option(False, "--all", help="Every zone in the catalog, ignoring home radius and region")
DAY = typer.Argument(None, help="Weekday name (default: the coming weekend, Saturday + Sunday)")
DATE = typer.Option(None, "--date", help="YYYY-MM-DD, a single day (overrides DAY)")
err = Console(stderr=True)


def _db() -> DB:
    try:
        return DB(Settings().db_path)
    except duckdb.IOException:
        err.print("Database busy (another powline process is running), try again.")
        raise typer.Exit(1) from None


def _zones(region: str | None, everything: bool) -> tuple[Zone, ...]:
    s = Settings()
    region = region or s.default_region
    if region and not everything and region not in REGIONS:
        raise typer.BadParameter(f"unknown region; choose from {', '.join(REGIONS)}")
    zs = select_zones(s.home_lat, s.home_lon, s.max_radius_mi, region, everything)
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
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise typer.BadParameter("use YYYY-MM-DD") from None


def _days(day: str | None, date_: str | None) -> list[date]:
    return [_iso(date_)] if date_ else [_day(day)] if day else weekend_dates(now_local().date())


def _sync(db: DB, zs: tuple[Zone, ...]) -> None:
    import asyncio

    async def go() -> list[str]:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            return await run_sync(db, client, now_local(), zs)

    for line in asyncio.run(go()):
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
        return [assess_all(db, d, now_local(), zones) for d in days]
    except NoData as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from None


@app.command()
def rank(day: str | None = DAY, date_: str | None = DATE, region: str | None = REGION, all_: bool = ALL) -> None:
    """Rank all zones for the weekend, a weekday or a date."""
    days = _days(day, date_)
    for tour, rows in zip(days, _rows(days, _zones(region, all_)), strict=True):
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
            if a.plan == "NONE"
            else f"{'/'.join(a.safe_aspects)} {briefing.ft(a.band_m[0]):,}-{briefing.ft(a.band_m[1]):,}",
            a.line_label,
        )
    console.print(t)
    for line in briefing.alert_lines(rows):
        console.print(line, style="bold red")


@app.command()
def plan(
    zone_slug: str,
    date_: str | None = typer.Option(None, "--date", help="YYYY-MM-DD (default: coming Saturday)"),
    partner: str = typer.Option("", "--partner", help="Touring partner's name (optional)"),
) -> None:
    """Write the Obsidian briefing (.md) and Garmin/CalTopo GPX for a zone."""
    if zone_slug not in BY_SLUG:
        raise typer.BadParameter(f"unknown zone; choose from {', '.join(BY_SLUG)}")
    tour, s = _iso(date_) if date_ else _day("saturday"), Settings()
    a = _rows([tour], (BY_SLUG[zone_slug],))[0][0]
    out = Path(s.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{tour}-{zone_slug}.md").write_text(briefing.markdown(a, tour, partner, s))
    (out / f"{tour}-{zone_slug}.gpx").write_text(briefing.gpx(a, tour))
    console.print(f"Wrote {out}/{tour}-{zone_slug}.md and .gpx: {a.line_label}")
    if not a.zone.verified:
        console.print("Unverified zone: check the .gpx pins on CalTopo before touring.", style="yellow")
    for line in briefing.alert_lines([a]):
        console.print(line, style="bold red")


@app.command()
def notify(day: str | None = DAY, date_: str | None = DATE, region: str | None = REGION, all_: bool = ALL) -> None:
    """Send the briefing to Telegram (if configured): the whole weekend in one message by default."""
    days = _days(day, date_)
    text = briefing.telegram_text(list(zip(days, _rows(days, _zones(region, all_)), strict=True)))
    try:
        sent = briefing.send_telegram(Settings(), text)
    except (httpx.HTTPStatusError, httpx.RequestError) as e:
        # Never print str(e): httpx embeds the request URL, which contains the bot token.
        status = f"HTTP {e.response.status_code}" if isinstance(e, httpx.HTTPStatusError) else "network error"
        err.print(f"Telegram failed: {status}")
        raise typer.Exit(1) from None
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
def log(
    zone_slug: str,
    date_: str = typer.Option(..., "--date", help="YYYY-MM-DD"),
    snowpack: str = typer.Option(..., prompt="Snowpack observations"),
    red_flags: str = typer.Option("", prompt="Red flags seen (cracking, whumpfs, ...)"),
    stance: str = typer.Option("", prompt="Stance tweaks"),
    quality: int = typer.Option(..., prompt="Line quality 1-5", min=1, max=5),
) -> None:
    """Record post-tour observations in DuckDB and the Obsidian note."""
    if zone_slug not in BY_SLUG:
        raise typer.BadParameter(f"unknown zone; choose from {', '.join(BY_SLUG)}")
    tour, s = _iso(date_), Settings()
    _db().save_log(zone_slug, tour, snowpack, red_flags, stance, quality)
    note = Path(s.output_dir) / f"{tour}-{zone_slug}.md"
    note.parent.mkdir(parents=True, exist_ok=True)
    head = "" if note.exists() else f"# {BY_SLUG[zone_slug].name}: {tour}\n"
    with note.open("a") as f:
        f.write(
            f"{head}\n## Post-tour log\n- Snowpack: {snowpack}\n- Red flags: {red_flags or 'none'}\n"
            f"- Stance tweaks: {stance or 'none'}\n- Line quality: {quality}/5\n"
        )
    console.print(f"Logged to DuckDB and {note}")
