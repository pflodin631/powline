"""Colorado resort catalog, region selection, inbounds scoring and the resort sync."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import httpx
import typer

from .analysis import Storm, Tel, snotel_summary, storm_summary
from .config import default_resort_region
from .db import DB
from .scoring import thin_base_penalty
from .service import KEEP, REFRESH_AFTER, NoData
from .sources import fetch_co_resort_reports, fetch_point_forecast, fetch_snotel
from .zones import M_TO_FT

REGIONS = ("front-range", "central", "northern", "san-juan")
PASSES = ("ikon", "epic", "independent")


@dataclass(frozen=True)
class Resort:
    slug: str
    name: str
    region: str
    pass_type: str
    lat: float
    lon: float
    mid_elev_m: int
    summit_elev_m: int
    snotel_ids: tuple[str, ...]
    onthesnow_slug: str
    wind_hold_mph: int


RESORTS: tuple[Resort, ...] = (
    Resort(
        "winter-park",
        "Winter Park",
        "front-range",
        "Ikon",
        39.8742,
        -105.7745,
        3350,
        3676,
        ("335:CO:SNTL", "551:CO:SNTL"),
        "winter-park-resort",
        40,
    ),
    Resort(
        "a-basin",
        "Arapahoe Basin",
        "front-range",
        "Ikon",
        39.6340,
        -105.8715,
        3650,
        3978,
        ("505:CO:SNTL", "602:CO:SNTL"),
        "arapahoe-basin-ski-area",
        42,
    ),
    Resort(
        "copper",
        "Copper Mountain",
        "front-range",
        "Ikon",
        39.4865,
        -106.1560,
        3450,
        3753,
        ("415:CO:SNTL", "485:CO:SNTL"),
        "copper-mountain-resort",
        40,
    ),
    Resort(
        "eldora",
        "Eldora",
        "front-range",
        "Ikon",
        39.9372,
        -105.5827,
        3110,
        3292,
        ("564:CO:SNTL", "663:CO:SNTL"),
        "eldora-mountain-resort",
        38,
    ),
    Resort(
        "loveland",
        "Loveland",
        "front-range",
        "Independent",
        39.6765,
        -105.9055,
        3550,
        3965,
        ("602:CO:SNTL", "505:CO:SNTL"),
        "loveland",
        42,
    ),
    Resort(
        "breckenridge",
        "Breckenridge",
        "front-range",
        "Epic",
        39.4775,
        -106.0725,
        3450,
        3962,
        ("531:CO:SNTL", "415:CO:SNTL"),
        "breckenridge",
        40,
    ),
    Resort(
        "keystone",
        "Keystone",
        "front-range",
        "Epic",
        39.5815,
        -105.9435,
        3350,
        3782,
        ("505:CO:SNTL", "602:CO:SNTL"),
        "keystone",
        40,
    ),
    Resort(
        "steamboat",
        "Steamboat",
        "northern",
        "Ikon",
        40.4572,
        -106.7715,
        2750,
        3221,
        ("709:CO:SNTL", "825:CO:SNTL"),
        "steamboat",
        38,
    ),
    Resort(
        "vail", "Vail", "central", "Epic", 39.6061, -106.3550, 3150, 3527, ("842:CO:SNTL", "485:CO:SNTL"), "vail", 40
    ),
    Resort(
        "beaver-creek",
        "Beaver Creek",
        "central",
        "Epic",
        39.5820,
        -106.5290,
        3050,
        3488,
        ("842:CO:SNTL", "1041:CO:SNTL"),
        "beaver-creek",
        40,
    ),
    Resort(
        "aspen-snowmass",
        "Aspen Snowmass",
        "central",
        "Ikon",
        39.1885,
        -106.9530,
        3250,
        3813,
        ("542:CO:SNTL", "737:CO:SNTL"),
        "aspen-snowmass",
        40,
    ),
    Resort(
        "crested-butte",
        "Crested Butte",
        "central",
        "Epic",
        38.8986,
        -106.9545,
        3200,
        3707,
        ("380:CO:SNTL", "737:CO:SNTL"),
        "crested-butte-mountain-resort",
        40,
    ),
    Resort(
        "monarch",
        "Monarch Mountain",
        "central",
        "Independent",
        38.5122,
        -106.3322,
        3450,
        3645,
        ("701:CO:SNTL", "680:CO:SNTL"),
        "monarch-mountain",
        40,
    ),
    Resort(
        "telluride",
        "Telluride",
        "san-juan",
        "Epic",
        37.9165,
        -107.8365,
        3350,
        4010,
        ("586:CO:SNTL", "713:CO:SNTL"),
        "telluride",
        42,
    ),
    Resort(
        "silverton",
        "Silverton Mountain",
        "san-juan",
        "Independent",
        37.8847,
        -107.6653,
        3650,
        4111,
        ("713:CO:SNTL", "629:CO:SNTL"),
        "silverton-mountain",
        45,
    ),
    Resort(
        "purgatory",
        "Purgatory",
        "san-juan",
        "Independent",
        37.6303,
        -107.8142,
        3150,
        3299,
        ("386:CO:SNTL", "629:CO:SNTL"),
        "purgatory",
        38,
    ),
    Resort(
        "wolf-creek",
        "Wolf Creek",
        "san-juan",
        "Independent",
        37.4722,
        -106.7936,
        3350,
        3628,
        ("874:CO:SNTL", "669:CO:SNTL"),
        "wolf-creek-ski-area",
        40,
    ),
)


def select_resorts(
    region: str | None = None, *, all_regions: bool = False, pass_filter: str | None = None
) -> list[Resort]:
    """Resorts in `region` (default: the configured one) or statewide, optionally one pass type."""
    out = list(RESORTS)
    if not all_regions:
        want = (region or default_resort_region()).strip().lower().replace(" ", "-").replace("_", "-")
        if want not in REGIONS:
            raise typer.BadParameter(f"unknown region {want!r}; choose from {', '.join(REGIONS)}")
        out = [r for r in out if r.region == want]
    if pass_filter:
        if pass_filter.lower() not in PASSES:
            raise typer.BadParameter(f"unknown pass {pass_filter!r}; choose from {', '.join(PASSES)}")
        out = [r for r in out if r.pass_type.lower() == pass_filter.lower()]
    return out


@dataclass(frozen=True)
class ResortAssessment:
    resort: Resort
    score: float
    status: str  # Good / Breezy / WIND HOLD RISK
    base_in: float | None
    open_pct: float | None
    swe72_in: float | None
    snow72_in: float | None
    fcst24_in: float | None
    fcst48_in: float | None
    peak_wind_mph: float | None
    live: bool  # resort-reported lift/run counts were available


def _best(*xs: float | None) -> float:
    return max([0.0, *(x for x in xs if x is not None)])  # SNOTEL depth deltas go negative as snow settles


def score_resort(
    resort: Resort,
    tel: Tel | None,
    today: Storm | None,
    next_day: Storm | None,
    report: dict[str, float | None] | None,
) -> ResortAssessment:
    """Inbounds powder score 0-100. No CAIC danger or leeward loading: lifts and patrol handle those."""
    rep = report or {}
    snow24 = _best(tel.depth[0] if tel else None, rep.get("snow_24h_in"))
    d72 = (tel.depth[2] if tel else None, rep.get("snow_72h_in"))
    snow72 = _best(*d72)
    swe72 = tel.swe[2] if tel else None
    f24 = None if today is None or today.forecast_snow_in is None else today.forecast_snow_in
    f48 = None if f24 is None else f24 + (next_day.forecast_snow_in or 0.0 if next_day else 0.0)
    base = rep.get("reported_base_in") or (tel.base_depth_in if tel else None)

    lifts_o, lifts_t, runs_o, runs_t = (rep.get(k) for k in ("lifts_open", "lifts_total", "runs_open", "runs_total"))
    open_frac = (
        runs_o / runs_t
        if runs_o is not None and runs_t
        else lifts_o / lifts_t
        if lifts_o is not None and lifts_t
        else None
    )

    score = 25.0
    score += min(30.0, 1.5 * snow24 + 0.5 * snow72 + 4 * max(0.0, swe72 or 0.0))
    score += min(25.0, 1.5 * (f24 or 0.0) + 0.5 * ((f48 or 0.0) - (f24 or 0.0)))
    score += 7.5 if open_frac is None else 15 * open_frac  # unknown terrain: assume half open
    score -= thin_base_penalty(base)
    cold = (
        tel is not None and tel.density_pct is not None and tel.density_pct <= 9 and today is not None
        and today.max_temp_f is not None and today.max_temp_f < 28
    )  # fmt: skip
    if cold:
        score += 10
    if today and today.freezing_level_ft is not None and today.freezing_level_ft > resort.mid_elev_m * M_TO_FT:
        score -= 10  # rain-affected or heavy snow at mid-mountain
    peak = today.day_peak_mph if today else None
    status = "Good"
    if peak is not None and peak >= resort.wind_hold_mph:
        status, score = "WIND HOLD RISK", score - 20
    elif peak is not None and peak >= 25:
        status, score = "Breezy", score - 5
    return ResortAssessment(
        resort, round(max(0.0, min(100.0, score)), 1), status, base,
        None if open_frac is None else 100 * open_frac, swe72, None if all(x is None for x in d72) else snow72,
        f24, f48, peak, open_frac is not None,
    )  # fmt: skip


def _fkey(r: Resort) -> str:
    return f"resort:{r.slug}"  # forecast_runs key; cannot collide with a zone slug


async def sync_resorts(
    db: DB, client: httpx.AsyncClient, now: datetime, resorts: Sequence[Resort]
) -> tuple[list[str], list[str]]:
    """SNOTEL, mid-mountain Open-Meteo and OnTheSnow for just these resorts. Returns (log, failed sources)."""
    bad = (httpx.HTTPError, ValueError)

    async def snotel() -> tuple[list[str], list[str]]:
        triplets = sorted({i for r in resorts for i in r.snotel_ids})
        try:
            for triplet, obs in (await fetch_snotel(client, triplets, now.date())).items():
                db.save_obs(triplet, obs)
        except bad as e:
            return [], [f"SNOTEL snow depth/SWE ({e})"]
        return [f"SNOTEL: {len(triplets)} stations"], []

    async def forecasts() -> tuple[list[str], list[str]]:
        res = await asyncio.gather(
            *(fetch_point_forecast(client, r.lat, r.lon, r.mid_elev_m) for r in resorts), return_exceptions=True
        )
        failed, ok = [], 0
        for r, x in zip(resorts, res, strict=True):
            if isinstance(x, BaseException):
                if not isinstance(x, bad):
                    raise x
                failed.append(f"Open-Meteo forecast for {r.name} ({x})")
            else:
                db.save_forecast(_fkey(r), x[1], now)
                ok += 1
        return [f"Open-Meteo: {ok} resorts"] if ok else [], failed

    async def reports() -> tuple[list[str], list[str]]:  # best effort: never a failure
        got = await fetch_co_resort_reports(client)
        db.save_reports(got, now)
        return [f"OnTheSnow: {len(got)} resorts"] if got else [], []

    parts = await asyncio.gather(snotel(), forecasts(), reports())
    db.prune(now - KEEP)
    return [x for log, _ in parts for x in log], [x for _, failed in parts for x in failed]


def resorts_need_sync(db: DB, now: datetime, resorts: Sequence[Resort]) -> bool:
    cached = [db.load_forecast(_fkey(r)) for r in resorts]
    return any(c is None or now - c[1] > REFRESH_AFTER for c in cached)


def assess_resorts(db: DB, resorts: Sequence[Resort], tour: date, now: datetime) -> list[ResortAssessment]:
    """Score resorts from cached data, best first. Raises NoData if never synced."""
    out: list[ResortAssessment] = []
    for r in resorts:
        cached = db.load_forecast(_fkey(r))
        if cached is None:
            continue
        fc = cached[0]
        tel = next((t for i in r.snotel_ids if (t := snotel_summary(db.load_obs(i)))), None)
        today = storm_summary(fc, now, tour)
        nxt = storm_summary(fc, now, tour + timedelta(days=1))
        out.append(score_resort(r, tel, today, nxt, db.load_report(r.onthesnow_slug)))
    if not out:
        raise NoData("No cached resort forecasts: run `powline resorts` without --no-sync.")
    return sorted(out, key=lambda a: a.score, reverse=True)
