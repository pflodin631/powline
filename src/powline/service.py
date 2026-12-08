"""Orchestration: sync upstream data into DuckDB, assess zones from the cache."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

import httpx

from .analysis import fin, match_caic, snotel_summary, storm_summary
from .corn import corn_window
from .db import DB
from .models import DENVER
from .scoring import BEYOND_CAIC, EXPIRED, STALE_FORECAST, STALE_SNOTEL, Assessment, assess
from .sources import fetch_caic, fetch_forecast, fetch_snotel, fetch_stations, nearest_station
from .zones import ZONES, Sport, Zone


class NoData(Exception):
    pass


STALE_AFTER = timedelta(hours=12)  # age that flags a forecast as stale
REFRESH_AFTER = timedelta(hours=1)  # age that triggers an auto-sync before reporting
CAIC_REACH_DAYS = 7  # today's CAIC rating is only carried this far ahead
KEEP = timedelta(days=7)  # well past watch's ~20h CAIC lookback


async def run_sync(
    db: DB, client: httpx.AsyncClient, now: datetime, zones: Sequence[Zone] = ZONES
) -> tuple[list[str], list[str]]:
    """Fetch everything concurrently and snapshot it. One failing source never stops the others.

    Returns (log lines, failed sources); a failed source keeps its cached data.
    """
    bad = (httpx.HTTPError, ValueError)  # ValueError covers bad JSON and pydantic validation

    async def caic() -> tuple[list[str], list[str]]:
        try:
            features = await fetch_caic(client)
        except bad as e:
            return [], [f"CAIC avalanche ratings ({e})"]
        db.save_caic(features, now)
        return [f"CAIC: {len(features)} zone polygons"], []

    async def snotel() -> tuple[list[str], list[str]]:  # stations must resolve before their data can be fetched
        log: list[str] = []
        failed: list[str] = []
        new = [z for z in zones if not db.station_known(z.slug, z.plan_a.lat, z.plan_a.lon)]
        if new:  # resolve each zone's station once; "none nearby" is cached too
            try:
                stations = await fetch_stations(client)
                for z in new:
                    st = nearest_station(stations, z.plan_a.lat, z.plan_a.lon)
                    db.save_station(z.slug, z.plan_a.lat, z.plan_a.lon, st)
                    if st is None:
                        log.append(f"SNOTEL: no station near {z.name}")
            except bad as e:
                failed.append(f"SNOTEL station lookup ({e})")
        triplets = sorted({s[0] for z in zones if (s := db.station_for(z.slug))})
        if triplets:
            try:
                for triplet, obs in (await fetch_snotel(client, triplets, now.date())).items():
                    db.save_obs(triplet, obs)
                log.append(f"SNOTEL: {len(triplets)} stations")
            except bad as e:
                failed.append(f"SNOTEL snow depth/SWE ({e})")
        return log, failed

    async def forecasts() -> tuple[list[str], list[str]]:
        results = await asyncio.gather(*(fetch_forecast(client, z) for z in zones), return_exceptions=True)
        failed: list[str] = []
        ok = 0
        for z, res in zip(zones, results, strict=True):
            if isinstance(res, BaseException):
                if not isinstance(res, bad):
                    raise res
                failed.append(f"Open-Meteo forecast for {z.name} ({res})")
            else:
                db.save_forecast(z.slug, res[1], now)
                ok += 1
        return [f"Open-Meteo: {ok} zones"] if ok else [], failed

    parts = await asyncio.gather(caic(), snotel(), forecasts())
    db.prune(now - KEEP)  # sync clock, not DuckDB NOW(): stored times are naive Denver local
    return [x for log, _ in parts for x in log], [x for _, failed in parts for x in failed]


def assess_all(
    db: DB, tour: date, now: datetime, zones: Sequence[Zone] = ZONES, sport: Sport = "snowboard"
) -> list[Assessment]:
    """Score every zone from cached data, best first. Raises NoData if never synced."""
    features = db.load_caic()
    aware = now.replace(tzinfo=DENVER)
    sunday_start = datetime.combine(tour, time(), DENVER)
    out: list[Assessment] = []
    for z in zones:
        cached = db.load_forecast(z.slug)
        if cached is None:
            continue
        fc, fetched = cached
        hit = match_caic(features, z.plan_a.lon, z.plan_a.lat)
        st = db.station_for(z.slug)
        tel = snotel_summary(db.load_obs(st[0])) if st else None
        props = hit.properties if hit else None
        warn = [STALE_FORECAST] if now - fetched > STALE_AFTER else []
        if props and props.end_date and props.end_date < aware:
            props, warn = None, [EXPIRED, *warn]  # fail closed: treated as no rating
        elif props and (tour - now.date()).days >= CAIC_REACH_DAYS:
            props, warn = None, [BEYOND_CAIC, *warn]
        if tel and now.date() - tel.as_of > timedelta(days=2):
            warn.append(STALE_SNOTEL)
        a = replace(assess(z, props, tel, storm_summary(fc, now, tour), sport), corn_window=corn_window(fc, tour, z))
        # CAIC rarely publishes Sunday before Saturday: carry the latest unexpired rating forward, marked (est)
        if tour.weekday() == 6 and props and (props.end_date is None or props.end_date < sunday_start):
            a = replace(a, caic_provisional=True)
        a.flags[:0] = warn
        out.append(a)
    if not out:
        raise NoData("No cached forecasts: run `powline sync` first.")
    return sorted(out, key=lambda a: a.score, reverse=True)


def needs_sync(db: DB, now: datetime, zones: Sequence[Zone]) -> bool:
    """True if any zone has no cached forecast or one older than REFRESH_AFTER."""
    cached = [db.load_forecast(z.slug) for z in zones]
    return any(c is None or now - c[1] > REFRESH_AFTER for c in cached)


def next_weekday(name: str, today: date) -> date:
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    try:
        target = names.index(name.lower())
    except ValueError:
        raise ValueError(f"unknown day {name!r}; use a weekday name like 'saturday'") from None
    return today + timedelta(days=(target - today.weekday()) % 7)


def weekend_dates(today: date) -> list[date]:
    """Upcoming Sat+Sun on weekdays, today+tomorrow on Saturday, just today on Sunday."""
    sat = next_weekday("saturday", today)
    return [today] if today.weekday() == 6 else [sat, sat + timedelta(days=1)]


def week_dates(anchor: date) -> list[date]:
    """Monday to Sunday of the week containing anchor."""
    mon = anchor - timedelta(days=anchor.weekday())
    return [mon + timedelta(days=i) for i in range(7)]


def span_dates(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


@dataclass(frozen=True)
class Outlook:
    zone: str
    snow_5d: float
    snow_d5_10: float
    gust_5d: float
    gust_d5_10: float


async def fetch_outlook(client: httpx.AsyncClient, now: datetime, zones: Sequence[Zone] = ZONES) -> list[Outlook]:
    """Live 10-day Open-Meteo totals per zone, split at +5 days. Not cached, never scored."""
    results = await asyncio.gather(*(fetch_forecast(client, z, days=10) for z in zones))
    cut, end = now + timedelta(days=5), now + timedelta(days=10)
    out: list[Outlook] = []
    for z, (fc, _) in zip(zones, results, strict=True):
        h = fc.hourly
        a = [i for i, t in enumerate(h.time) if now < t <= cut]
        b = [i for i, t in enumerate(h.time) if cut < t <= end]
        out.append(
            Outlook(
                z.name,
                round(sum(fin(h.snowfall[i] for i in a)), 1),
                round(sum(fin(h.snowfall[i] for i in b)), 1),
                max(fin(h.wind_gusts_10m[i] for i in a), default=0.0),
                max(fin(h.wind_gusts_10m[i] for i in b), default=0.0),
            )
        )
    return out


POWDER = "powder"
GREEN_LIGHT = "green-light"
GREEN_SWE_IN = 0.5


def watch_triggers(
    db: DB, tours: Sequence[date], now: datetime, zones: Sequence[Zone], threshold_in: float, sport: Sport = "snowboard"
) -> list[tuple[date, Assessment, str, str]]:
    """Unsent (tour, assessment, trigger, reason) for powder dumps and post-storm danger drops."""
    # one issuance back, not one snapshot: every rank/notify sync adds a snapshot and would hide the drop
    before = db.load_caic(hours_back=20)
    out: list[tuple[date, Assessment, str, str]] = []
    for tour in tours:
        for a in assess_all(db, tour, now, zones, sport):
            fired: list[tuple[str, str]] = []
            if (f := a.forecast_snow_in) is not None and f >= threshold_in:
                fired.append((POWDER, f'{f:.1f}" forecast'))
            prev = match_caic(before, a.zone.plan_a.lon, a.zone.plan_a.lat)
            was = prev.properties.danger_level if prev else -1
            lvl = a.caic.danger_level if a.caic else -1  # None when missing or expired
            swe = a.tel.swe[2] if a.tel else None
            if was >= 3 and 1 <= lvl <= 2 and swe is not None and swe >= GREEN_SWE_IN:
                fired.append((GREEN_LIGHT, f'CAIC {was}→{lvl} after {swe:+.1f}" SWE'))
            out += [(tour, a, t, why) for t, why in fired if not db.alert_sent(tour, a.zone.slug, t)]
    return out


@dataclass(frozen=True)
class RegionTrip:
    region: str
    avg_score: float
    peak: Assessment
    peak_day: date
    snow_in: float  # best zone's cumulative forecast snow over the window


def trip_regions(days: Sequence[tuple[date, Sequence[Assessment]]]) -> list[RegionTrip]:
    """Group multi-day assessments by region, best average first."""
    by: dict[str, list[tuple[date, Assessment]]] = {}
    for d, rows in days:
        for a in rows:
            by.setdefault(a.zone.region, []).append((d, a))
    out: list[RegionTrip] = []
    for region, xs in by.items():
        snow: dict[str, float] = {}
        for _, a in xs:
            snow[a.zone.slug] = snow.get(a.zone.slug, 0.0) + (a.forecast_snow_in or 0.0)  # None: beyond forecast
        day, peak = max(xs, key=lambda x: x[1].score)
        out.append(RegionTrip(region, round(sum(a.score for _, a in xs) / len(xs), 1), peak, day, max(snow.values())))
    return sorted(out, key=lambda r: r.avg_score, reverse=True)


def trip_start(today: date) -> date:
    """Upcoming Friday; today on a Saturday or Sunday (that weekend is already under way)."""
    return today if today.weekday() >= 5 else next_weekday("friday", today)
