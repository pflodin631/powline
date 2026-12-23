"""Async HTTP fetchers for CAIC, NRCS AWDB and Open-Meteo."""

import asyncio
import json
import math
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta

import httpx
from pydantic import BaseModel

from .analysis import compass
from .models import DENVER, AwdbStation, CaicFeature, DayObs, Forecast, Station
from .zones import Spot, Zone

CAIC_URL = "https://api.avalanche.org/v2/public/products/map-layer"
AWDB = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
EPQS_URL = "https://epqs.nationalmap.gov/v1/json"  # USGS 3DEP point elevation; slow (~20 s) and often 504s
STENCIL_M = 30.0  # spacing of the N/S/E/W points around a pin for slope and aspect
HOURLY = "snowfall,precipitation,temperature_2m,freezing_level_height,wind_speed_80m,wind_direction_80m,wind_gusts_10m"
ATTEMPTS = 3
BACKOFF_S = 0.5


async def _get(client: httpx.AsyncClient, url: str, params: Mapping[str, str] | None = None) -> bytes:
    for attempt in range(ATTEMPTS):
        try:
            r = await client.get(url, params=params)
            if r.status_code < 500 and r.status_code != 429:
                r.raise_for_status()
                return r.content
        except httpx.TransportError:
            if attempt == ATTEMPTS - 1:
                raise
        if attempt == ATTEMPTS - 1:
            raise httpx.HTTPError(f"GET {url} failed after {ATTEMPTS} attempts")
        await asyncio.sleep(BACKOFF_S * 2**attempt)
    raise AssertionError("unreachable")


class _Raw(BaseModel):
    features: list[dict[str, object]]


async def fetch_caic(client: httpx.AsyncClient) -> list[CaicFeature]:
    raw = _Raw.model_validate_json(await _get(client, CAIC_URL))
    out: list[CaicFeature] = []
    for f in raw.features:
        props = f.get("properties")
        if isinstance(props, dict) and props.get("center_id") == "CAIC" and f.get("geometry"):
            out.append(CaicFeature.model_validate(f))
    return out


async def fetch_stations(client: httpx.AsyncClient) -> list[Station]:
    body = await _get(client, f"{AWDB}/stations", {"stateCode": "CO", "networkCode": "SNTL"})
    items = json.loads(body)
    # The endpoint has been seen to ignore its filters, so filter again here.
    return [
        s
        for s in (
            Station.model_validate(i) for i in items if i.get("stateCode") == "CO" and i.get("networkCode") == "SNTL"
        )
        if s.end_date is None or s.end_date.startswith("2100")
    ]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(a))


def nearest_station(
    stations: Sequence[Station], lat: float, lon: float, max_km: float = 40, min_elev_ft: float = 9000
) -> Station | None:
    ok = [
        s for s in stations if s.elevation >= min_elev_ft and haversine_km(lat, lon, s.latitude, s.longitude) <= max_km
    ]
    return min(ok, key=lambda s: haversine_km(lat, lon, s.latitude, s.longitude), default=None)


async def fetch_snotel(client: httpx.AsyncClient, triplets: Sequence[str], today: date) -> dict[str, list[DayObs]]:
    params = {
        "stationTriplets": ",".join(triplets),
        "elements": "WTEQ,SNWD,TOBS",
        "duration": "DAILY",
        "beginDate": (today - timedelta(days=7)).isoformat(),
        "endDate": today.isoformat(),
    }
    items = json.loads(await _get(client, f"{AWDB}/data", params))
    out: dict[str, list[DayObs]] = {}
    for item in items:
        st = AwdbStation.model_validate(item)
        days: dict[date, DayObs] = {}
        for series in st.data:
            field = {"WTEQ": "wteq", "SNWD": "snwd", "TOBS": "tobs"}.get(series.stationElement.elementCode)
            if not field:
                continue
            for v in series.values:
                d = date.fromisoformat(v.date)
                setattr(days.setdefault(d, DayObs(day=d)), field, v.value)
        out[st.stationTriplet] = [days[d] for d in sorted(days)]
    return out


FORECAST_DAYS = 16  # Open-Meteo hard max


async def fetch_forecast(client: httpx.AsyncClient, zone: Zone, days: int = FORECAST_DAYS) -> tuple[Forecast, str]:
    return await fetch_point_forecast(client, zone.plan_a.lat, zone.plan_a.lon, zone.summit_m, days)


async def fetch_point_forecast(
    client: httpx.AsyncClient, lat: float, lon: float, elev_m: float, days: int = FORECAST_DAYS
) -> tuple[Forecast, str]:
    params = {
        "latitude": str(lat),
        "longitude": str(lon),
        "hourly": HOURLY,
        "elevation": str(elev_m),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "temperature_unit": "fahrenheit",
        "timezone": "America/Denver",
        "past_days": "3",
        "forecast_days": str(days),
    }
    body = await _get(client, OPEN_METEO_URL, params)
    return Forecast.model_validate_json(body), body.decode()


def now_local() -> datetime:
    return datetime.now(DENVER).replace(tzinfo=None)


async def fetch_elevation(client: httpx.AsyncClient, lat: float, lon: float) -> float:
    """Ground elevation in metres. ValueError when EPQS has no data there (it answers 200 with plain text)."""
    params = {"x": str(lon), "y": str(lat), "wkid": "4326", "units": "Meters", "includeDate": "false"}
    body = await _get(client, EPQS_URL, params)
    try:
        v = float(json.loads(body)["value"])
    except (ValueError, KeyError, TypeError):
        v = -1e6
    if v < -1000:  # EPQS no-data sentinel is -1000000
        raise ValueError(f"USGS EPQS has no elevation for {lat:.5f}, {lon:.5f} (outside US coverage?)")
    return v


async def measure_spot(client: httpx.AsyncClient, name: str, lat: float, lon: float) -> Spot:
    """Pin elevation, plus slope and downhill aspect from points STENCIL_M north, south, east and west of it."""
    dlat = STENCIL_M / 111_320
    dlon = dlat / math.cos(math.radians(lat))
    pts = ((lat, lon), (lat + dlat, lon), (lat - dlat, lon), (lat, lon + dlon), (lat, lon - dlon))
    c, n, s, e, w = await asyncio.gather(*(fetch_elevation(client, la, lo) for la, lo in pts))
    gx, gy = (e - w) / (2 * STENCIL_M), (n - s) / (2 * STENCIL_M)  # rise per metre toward east / north
    slope = round(math.degrees(math.atan(math.hypot(gx, gy))))
    downhill = compass(math.degrees(math.atan2(-gx, -gy)))  # bearing of steepest descent, clockwise from north
    return Spot(f"{name} {downhill} slope", lat, lon, round(c), (slope, slope), (downhill,))


ONTHESNOW_URL = "https://www.onthesnow.com/colorado/skireport"
_ROW = re.compile(r"<tr[^>]*>\s*<td[^>]*>\s*<a[^>]*href=\"/colorado/([\w-]+)/skireport\"[^>]*>.*?</tr>", re.S)
_CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_LAST24 = re.compile(r"Last 24 hours · (\d+(?:\.\d+)?)")


def _nums(cell: str) -> list[float]:
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", re.sub(r"<!--.*?-->|<[^>]+>", " ", cell))]


def parse_resort_reports(html: str) -> dict[str, dict[str, float | None]]:
    """OnTheSnow table rows -> {slug: report}. Columns: name, pass, 3-day snowfall, forecast, base, lifts, runs.

    24 h snowfall is only in the chart's labels. A base range ("10-19") becomes its midpoint.
    """
    out: dict[str, dict[str, float | None]] = {}
    for m in _ROW.finditer(html):
        cells = [_nums(c) for c in _CELL.findall(m.group(0))]
        if len(cells) < 7:
            continue
        snow, base, lifts, runs = cells[2], cells[4], cells[5], cells[6]
        last24 = _LAST24.search(m.group(0))
        out[m.group(1)] = {
            "reported_base_in": sum(base) / len(base) if base else None,
            "snow_24h_in": float(last24.group(1)) if last24 else None,
            "snow_72h_in": snow[0] if snow else None,
            "lifts_open": lifts[0] if len(lifts) == 2 else None,
            "lifts_total": lifts[1] if len(lifts) == 2 else None,
            "runs_open": runs[0] if len(runs) == 2 else None,
            "runs_total": runs[1] if len(runs) == 2 else None,
        }
    return out


async def fetch_co_resort_reports(client: httpx.AsyncClient | None = None) -> dict[str, dict[str, float | None]]:
    """Best effort: {} if OnTheSnow is unreachable. ValueError if the page loads but no resort parses."""
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) powline"}
    try:
        async with httpx.AsyncClient(follow_redirects=True) as own:
            r = await (client or own).get(ONTHESNOW_URL, headers=headers, timeout=10)
        r.raise_for_status()
    except httpx.HTTPError:
        return {}
    if not (got := parse_resort_reports(r.text)):
        raise ValueError("page loaded but no resorts parsed; its layout may have changed")
    return got
