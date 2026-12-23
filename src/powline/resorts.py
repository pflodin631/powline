"""Colorado resort catalog, region selection, inbounds scoring and the resort sync."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import httpx
import typer

from .analysis import Storm, Tel, fresh_weight, snotel_summary, storm_summary
from .config import default_resort_region
from .db import DB
from .scoring import thin_base_penalty
from .service import KEEP, REFRESH_AFTER, NoData
from .sources import fetch_co_resort_reports, fetch_point_forecast, fetch_snotel, haversine_km
from .zones import M_TO_FT

REGIONS = ("front-range", "central", "northern", "san-juan")
# (lat, lon, elevation ft) of each resort SNOTEL station (NRCS AWDB); weights SNOTEL against OnTheSnow
STATIONS: dict[str, tuple[float, float, float]] = {
    "1041:CO:SNTL": (39.59871, -106.51113, 8530),
    "335:CO:SNTL": (39.80364, -105.77786, 11300),
    "380:CO:SNTL": (38.89435, -106.95327, 10190),
    "387:CO:SNTL": (37.65751, -107.80287, 8990),
    "415:CO:SNTL": (39.48917, -106.17154, 10500),
    "485:CO:SNTL": (39.38014, -106.19784, 11310),
    "505:CO:SNTL": (39.64646, -105.8694, 11110),
    "531:CO:SNTL": (39.36092, -106.05999, 11600),
    "542:CO:SNTL": (39.07543, -106.61154, 10570),
    "551:CO:SNTL": (40.53285, -105.88747, 10140),
    "564:CO:SNTL": (39.93659, -105.59031, 9700),
    "586:CO:SNTL": (37.79895, -107.92475, 10190),
    "602:CO:SNTL": (39.67428, -105.90264, 11410),
    "629:CO:SNTL": (37.84737, -107.72657, 10030),
    "663:CO:SNTL": (40.03581, -105.5452, 9940),
    "680:CO:SNTL": (38.81982, -106.58962, 9600),
    "701:CO:SNTL": (38.48864, -106.33967, 10790),
    "709:CO:SNTL": (40.36735, -106.74118, 9390),
    "713:CO:SNTL": (37.89168, -107.71389, 11060),
    "737:CO:SNTL": (39.01467, -107.04933, 10640),
    "825:CO:SNTL": (40.5374, -106.67655, 10610),
    "840:CO:SNTL": (37.48563, -106.83528, 10140),
    "842:CO:SNTL": (39.61765, -106.38019, 10290),
    "874:CO:SNTL": (37.47903, -106.80234, 10930),
}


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
        ("387:CO:SNTL", "629:CO:SNTL"),
        "durango-mountain-resort",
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
        ("874:CO:SNTL", "840:CO:SNTL"),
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
    freezing_level_ft: float | None = None  # tour-day daytime max


def snotel_trust(resort: Resort, triplet: str | None) -> float:
    """How far one SNOTEL station represents the resort: 0.9 right at it and level with mid-mountain, 0.2 floor.

    Falls 0.02 per km and 0.02 per 100 ft of elevation gap; unknown station = 0.5.
    """
    if triplet not in STATIONS:
        return 0.5
    lat, lon, elev = STATIONS[triplet]
    km, dz = haversine_km(resort.lat, resort.lon, lat, lon), abs(elev - resort.mid_elev_m * M_TO_FT)
    return max(0.2, 0.9 - 0.02 * km - 0.0002 * dz)


def _snow(snotel: float | None, reported: float | None, trust: float = 0.5) -> float:
    """Blend SNOTEL (a point sensor that settles) with OnTheSnow (resort-reported) by `trust` in SNOTEL.

    A report more than 3x SNOTEL plus 10" is treated as an outlier and ignored, unless the station is a poor proxy
    (trust < 0.5): a far or off-elevation sensor missing the storm must not veto the resort's own report.
    """
    if snotel is None or reported is None:
        return max(0.0, snotel or reported or 0.0)  # SNOTEL depth deltas go negative as snow settles
    snotel = max(0.0, snotel)
    return snotel if trust >= 0.5 and reported > 3 * snotel + 10 else trust * snotel + (1 - trust) * reported


def score_resort(
    resort: Resort,
    tel: Tel | None,
    today: Storm | None,
    next_day: Storm | None,
    report: dict[str, float | None] | None,
    trust: float = 0.5,
) -> ResortAssessment:
    """Inbounds powder score 0-100. No CAIC danger or leeward loading: lifts and patrol handle those."""
    rep = report or {}
    snow24 = _snow(tel.depth[0] if tel else None, rep.get("snow_24h_in"), trust)
    d72 = (tel.depth[2] if tel else None, rep.get("snow_72h_in"))
    snow72 = _snow(*d72, trust)
    fresh = fresh_weight(today.days_out if today else 0)  # observed snow is as of now, not the tour day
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
    score += min(30.0, fresh * (1.5 * snow24 + 0.5 * snow72))  # SWE is the same snow again: display only
    prev24 = today.prev24_in if today else 0.0
    score += min(25.0, 1.5 * (f24 or 0.0) + prev24 + 0.5 * ((f48 or 0.0) - (f24 or 0.0)))
    score += 7.5 if open_frac is None else 15 * open_frac  # unknown terrain: assume half open
    score -= thin_base_penalty(base)
    if tel and tel.density_pct is not None and today and today.max_temp_f is not None:
        # cold smoke: full at density <=9% and high <28F, fading to 0 by 12% / 31F; needs fresh snow to matter
        dry = min(1.0, max(0.0, (12 - tel.density_pct) / 3)) * min(1.0, max(0.0, (31 - today.max_temp_f) / 3))
        score += 10 * dry * min(1.0, (fresh * snow72 + prev24 + (f48 or 0.0)) / 3)
    fl = today.freezing_level_ft if today else None
    # freezing level: ramp 0 at 1000 ft below mid-mountain to 10 at 1500 ft above; halved with no snow forecast
    if fl is not None:
        warm = min(1.0, max(0.0, (fl - resort.mid_elev_m * M_TO_FT + 1000) / 2500))
        score -= 10 * warm * (0.5 + 0.5 * min(1.0, f48 or 0.0))
    peak = today.day_peak_mph if today else None
    status = "Good"
    if peak is not None:  # ramps: -5 by 30 mph, then -15 more over the last 10 mph before the hold threshold
        breezy = min(1.0, max(0.0, (peak - 20) / 10))
        hold = min(1.0, max(0.0, (peak - resort.wind_hold_mph + 10) / 10))
        score -= 5 * breezy + 15 * hold
        status = "WIND HOLD RISK" if peak >= resort.wind_hold_mph else "Breezy" if peak >= 25 else "Good"
    return ResortAssessment(
        resort, round(max(0.0, min(100.0, score)), 1), status, base,
        None if open_frac is None else 100 * open_frac, swe72, None if all(x is None for x in d72) else snow72,
        f24, f48, peak, open_frac is not None, fl,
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

    async def reports() -> tuple[list[str], list[str]]:  # an outage is silent; an unparseable page is not
        try:
            got = await fetch_co_resort_reports(client)
        except ValueError as e:
            return [], [f"OnTheSnow lift/run counts ({e})"]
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
        hit = next(((t, i) for i in r.snotel_ids if (t := snotel_summary(db.load_obs(i)))), None)
        tel, trust = (hit[0], snotel_trust(r, hit[1])) if hit else (None, 0.5)
        today = storm_summary(fc, now, tour)
        nxt = storm_summary(fc, now, tour + timedelta(days=1))
        out.append(score_resort(r, tel, today, nxt, db.load_report(r.onthesnow_slug), trust))
    if not out:
        raise NoData("No cached resort forecasts: run `powline resorts` without --no-sync.")
    return sorted(out, key=lambda a: a.score, reverse=True)
