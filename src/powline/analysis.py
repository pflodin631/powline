"""Pure functions: spatial matching, SNOTEL deltas, storm/wind summaries."""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from shapely.geometry import Point, shape

from .models import CaicFeature, DayObs, Forecast
from .zones import M_TO_FT

COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
SLAB_WIND_MPH = 25.0
LOADING_MIN_MPH = 10.0


def compass(deg: float) -> str:
    return COMPASS[round(deg % 360 / 45) % 8]


def fresh_weight(days_out: int) -> float:
    """Share of already-fallen snow still counted as fresh on the tour day: settles/wind-packs, gone after 4 days."""
    return max(0.0, 1 - days_out / 4)


def angle_diff(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def fin(xs: Iterable[float]) -> list[float]:
    return [x for x in xs if not math.isnan(x)]


def match_caic(features: Sequence[CaicFeature], lon: float, lat: float) -> CaicFeature | None:
    """Point-in-polygon against whatever zone polygons CAIC is publishing right now."""
    pt = Point(lon, lat)
    hits = [(g.area, f) for f in features if (g := shape(f.geometry)).covers(pt)]
    return min(hits, key=lambda h: h[0])[1] if hits else None


@dataclass(frozen=True)
class Tel:
    swe: tuple[float | None, float | None, float | None]  # 24h, 48h, 72h deltas (in)
    depth: tuple[float | None, float | None, float | None]
    density_pct: float | None  # 72h new-snow density
    as_of: date
    base_depth_in: float | None = None  # latest non-null SNWD
    base_swe_in: float | None = None  # latest non-null WTEQ


def snotel_summary(obs: Sequence[DayObs]) -> Tel | None:
    by_day = {o.day: o for o in obs if o.wteq is not None or o.snwd is not None}
    if not by_day:
        return None
    last = max(by_day)

    # per-field newest day: a depth-only latest day must not null out the SWE deltas,
    # but a sensor more than a day behind is dead, not lagging
    valid = {
        f: d
        if (d := max((day for day, o in by_day.items() if getattr(o, f) is not None), default=None)) is not None
        and last - d <= timedelta(days=1)
        else None
        for f in ("wteq", "snwd")
    }

    def delta(field: str, n: int) -> float | None:
        newest = valid[field]
        if newest is None:
            return None
        a = getattr(by_day[newest], field)
        prev = by_day.get(newest - timedelta(days=n))
        b = getattr(prev, field) if prev else None
        return None if a is None or b is None else round(a - b, 1)

    swe = (delta("wteq", 1), delta("wteq", 2), delta("wteq", 3))
    depth = (delta("snwd", 1), delta("snwd", 2), delta("snwd", 3))
    aligned = valid["wteq"] is not None and valid["wteq"] == valid["snwd"]  # else the 72h windows are offset
    dens = round(100 * swe[2] / depth[2], 1) if aligned and swe[2] is not None and depth[2] and depth[2] > 0 else None
    base_swe = by_day[valid["wteq"]].wteq if valid["wteq"] else None
    base_depth = by_day[valid["snwd"]].snwd if valid["snwd"] else None

    return Tel(swe, depth, dens, last, base_depth, base_swe)


@dataclass(frozen=True)
class Storm:
    trailing72_in: float
    forward_in: float  # snowfall in the 48h before tour-day 16:00, from now at the earliest; hours in forward_h
    freezing_ft: float | None
    freezing_trend: str  # rising / falling / steady
    temp_f: float | None  # mean over the storm-to-tour window
    wind_mph: float  # dominant ridge-top speed (mean over window)
    wind_from_deg: float
    max_wind_mph: float
    slab_risk: bool
    forecast_snow_in: float | None = 0.0  # tour-day 24h snowfall; None = tour day not in forecast
    day_peak_mph: float | None = None  # tour-day 06-16h peak of 80 m wind and 10 m gusts
    day_wind_mph: float | None = None  # tour-day 06-16h mean 80 m wind
    max_temp_f: float | None = None  # tour-day daytime high
    freezing_level_ft: float | None = None  # tour-day daytime max
    forward_h: int = 48  # hours forward_in covers
    prev24_in: float = 0.0  # forecast snow in the 24h before tour-day midnight (from now at the earliest)
    days_out: int = 0  # tour date minus today; observed snow goes stale as this grows


def storm_summary(fc: Forecast, now: datetime, tour: date) -> Storm:
    """`now`/times are naive America/Denver local. Window = now-72h .. tour day 16:00 (wind/temp: last 7 days of it)."""
    h = fc.hourly
    to_ft = M_TO_FT if fc.hourly_units.get("freezing_level_height") == "m" else 1.0
    t0, t1 = now - timedelta(hours=72), datetime.combine(tour, datetime.min.time()).replace(hour=16)
    idx = [i for i, t in enumerate(h.time) if t0 <= t <= max(t1, now)]
    past = [i for i in idx if h.time[i] <= now]
    win = [i for i in idx if h.time[i] >= t1 - timedelta(days=7)]  # wind/temp: at most the 7d before the tour
    fwd = [i for i in idx if now < h.time[i] <= now + timedelta(hours=48)]  # freezing-level trend only
    d0 = datetime.combine(tour, datetime.min.time())
    prev = [i for i in idx if max(now, d0 - timedelta(hours=24)) < h.time[i] <= d0]
    pre = [i for i in idx if max(now, t1 - timedelta(hours=48)) < h.time[i] <= t1]

    def snow(ix: Sequence[int]) -> float:
        return round(math.fsum(fin(h.snowfall[i] for i in ix)), 1)

    def mean(xs: Sequence[float]) -> float | None:
        return sum(xs) / len(xs) if xs else None

    fl1 = mean(fin(h.freezing_level_height[i] for i in fwd if h.time[i] <= now + timedelta(hours=24)))
    fl2 = mean(fin(h.freezing_level_height[i] for i in fwd if h.time[i] > now + timedelta(hours=24)))
    trend = "steady"
    if fl1 is not None and fl2 is not None:
        d = (fl2 - fl1) * to_ft
        trend = "rising" if d > 150 else "falling" if d < -150 else "steady"

    ws = [(i, h.wind_speed_80m[i]) for i in win if not math.isnan(h.wind_speed_80m[i])]
    sx = sum(
        s * math.sin(math.radians(h.wind_direction_80m[i])) for i, s in ws if not math.isnan(h.wind_direction_80m[i])
    )
    sy = sum(
        s * math.cos(math.radians(h.wind_direction_80m[i])) for i, s in ws if not math.isnan(h.wind_direction_80m[i])
    )
    wind_dir = math.degrees(math.atan2(sx, sy)) % 360 if (sx or sy) else 0.0
    wind = mean([s for _, s in ws]) or 0.0

    slab = False
    for i, s in ws:
        if s > SLAB_WIND_MPH:  # strong wind during or within 6h after snowfall
            recent = range(max(0, i - 6), i + 1)
            if any(h.snowfall[j] >= 0.02 for j in recent):
                slab = True
                break

    temp = mean(fin(h.temperature_2m[i] for i in win))
    day = [i for i, t in enumerate(h.time) if t.date() == tour]
    dayt = [i for i in day if 6 <= h.time[i].hour <= 16]
    day_ws = fin(h.wind_speed_80m[i] for i in dayt)
    peak = max([*day_ws, *fin(h.wind_gusts_10m[i] for i in dayt)], default=None)
    tmax = max(fin(h.temperature_2m[i] for i in dayt), default=None)
    flmax = max(fin(h.freezing_level_height[i] for i in dayt), default=None)
    fl_now = fin(h.freezing_level_height[i] for i in past[-1:]) if past else []
    return Storm(
        trailing72_in=snow(past),
        forward_in=snow(pre),
        freezing_ft=round(fl_now[0] * to_ft) if fl_now else None,
        freezing_trend=trend,
        temp_f=None if temp is None else round(temp, 1),
        wind_mph=round(wind, 1),
        wind_from_deg=round(wind_dir),
        max_wind_mph=round(max((s for _, s in ws), default=0.0), 1),
        slab_risk=slab,
        forecast_snow_in=snow(day) if day else None,
        day_peak_mph=peak,
        day_wind_mph=mean(day_ws),
        forward_h=len(pre),
        prev24_in=snow(prev),
        days_out=max(0, (tour - now.date()).days),
        max_temp_f=None if tmax is None else round(tmax),
        freezing_level_ft=None if flmax is None else round(flmax * to_ft),
    )


def wind_aspects(speed_mph: float, from_deg: float) -> tuple[set[str], set[str]]:
    """(leeward/loaded, windward/scoured) aspects. Wind from D loads slopes facing D+180."""
    if speed_mph < LOADING_MIN_MPH:
        return set(), set()
    lee = {a for k, a in enumerate(COMPASS) if angle_diff(k * 45, from_deg + 180) <= 67.5}
    scoured = {a for k, a in enumerate(COMPASS) if angle_diff(k * 45, from_deg) <= 67.5}
    return lee, scoured
