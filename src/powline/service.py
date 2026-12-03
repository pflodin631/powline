"""Orchestration: sync upstream data into DuckDB, assess zones from the cache."""

import asyncio
from datetime import date, datetime, timedelta

import httpx

from .analysis import match_caic, snotel_summary, storm_summary
from .db import DB
from .scoring import Assessment, assess
from .sources import fetch_caic, fetch_forecast, fetch_snotel, fetch_stations, nearest_station
from .zones import ZONES


class NoData(Exception):
    pass


async def run_sync(db: DB, client: httpx.AsyncClient, now: datetime) -> list[str]:
    """Fetch everything and snapshot it. Returns human-readable log lines."""
    log: list[str] = []
    features = await fetch_caic(client)
    db.save_caic(features, now)
    log.append(f"CAIC: {len(features)} zone polygons")

    if any(db.station_for(z.slug) is None for z in ZONES):  # first run: resolve stations once
        stations = await fetch_stations(client)
        for z in ZONES:
            st = nearest_station(stations, z.trailhead.lat, z.trailhead.lon)
            if st:
                db.save_station(z.slug, st)
            else:
                log.append(f"SNOTEL: no station near {z.name}")
    triplets = sorted({s[0] for z in ZONES if (s := db.station_for(z.slug))})
    if triplets:
        for triplet, obs in (await fetch_snotel(client, triplets, now.date())).items():
            db.save_obs(triplet, obs)
        log.append(f"SNOTEL: {len(triplets)} stations")

    results = await asyncio.gather(*(fetch_forecast(client, z) for z in ZONES))
    for z, (_, raw) in zip(ZONES, results, strict=True):
        db.save_forecast(z.slug, raw, now)
    log.append(f"Open-Meteo: {len(results)} zones")
    return log


def assess_all(db: DB, tour: date, now: datetime) -> list[Assessment]:
    """Score every zone from cached data, best first. Raises NoData if never synced."""
    features = db.load_caic()
    out: list[Assessment] = []
    for z in ZONES:
        fc = db.load_forecast(z.slug)
        if fc is None:
            continue
        hit = match_caic(features, z.trailhead.lon, z.trailhead.lat)
        st = db.station_for(z.slug)
        tel = snotel_summary(db.load_obs(st[0])) if st else None
        out.append(assess(z, hit.properties if hit else None, tel, storm_summary(fc, now, tour)))
    if not out:
        raise NoData("No cached forecasts: run `powline sync` first.")
    return sorted(out, key=lambda a: a.score, reverse=True)


def next_weekday(name: str, today: date) -> date:
    names = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    try:
        target = names.index(name.lower())
    except ValueError:
        raise ValueError(f"unknown day {name!r}; use a weekday name like 'saturday'") from None
    return today + timedelta(days=(target - today.weekday()) % 7)
