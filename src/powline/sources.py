"""Async HTTP fetchers for CAIC, NRCS AWDB and Open-Meteo."""

import asyncio
import json
import math
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta

import httpx
from pydantic import BaseModel

from .models import AwdbStation, CaicFeature, DayObs, Forecast, Station
from .zones import Zone

CAIC_URL = "https://api.avalanche.org/v2/public/products/map-layer"
AWDB = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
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


async def fetch_forecast(client: httpx.AsyncClient, zone: Zone) -> tuple[Forecast, str]:
    params = {
        "latitude": str(zone.trailhead.lat),
        "longitude": str(zone.trailhead.lon),
        "hourly": HOURLY,
        "elevation": str(zone.summit_m),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "temperature_unit": "fahrenheit",
        "timezone": "America/Denver",
        "past_days": "3",
        "forecast_days": "7",
    }
    body = await _get(client, OPEN_METEO_URL, params)
    return Forecast.model_validate_json(body), body.decode()


def now_local() -> datetime:
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("America/Denver")).replace(tzinfo=None)
