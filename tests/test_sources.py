from datetime import date

import httpx
import pytest
import respx

from powline import sources
from powline.zones import BY_SLUG

from .conftest import raw


@respx.mock
async def test_caic_keeps_only_caic_features() -> None:
    respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
    async with httpx.AsyncClient() as c:
        feats = await sources.fetch_caic(c)
    assert len(feats) == 10
    assert all(1 <= f.properties.danger_level <= 5 for f in feats)


@respx.mock
async def test_stations_filtered_client_side_and_nearest() -> None:
    respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
    async with httpx.AsyncClient() as c:
        sts = await sources.fetch_stations(c)
    assert all(s.state_code == "CO" and s.network_code == "SNTL" for s in sts)  # AL/SCAN row dropped
    z = BY_SLUG["berthoud-pass"].trailhead
    best = sources.nearest_station(sts, z.lat, z.lon)
    assert best and best.name == "Berthoud Summit"
    assert sources.nearest_station(sts, 35.0, -100.0) is None


@respx.mock
async def test_snotel_parses_daily_series() -> None:
    respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
    async with httpx.AsyncClient() as c:
        out = await sources.fetch_snotel(c, ["335:CO:SNTL"], date(2026, 12, 3))
    obs = out["335:CO:SNTL"]
    assert obs == sorted(obs, key=lambda o: o.day)
    assert obs[0].wteq is not None and obs[0].snwd is not None and obs[0].tobs is not None


@respx.mock
async def test_forecast_and_retry_on_5xx(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources, "BACKOFF_S", 0)
    route = respx.get(sources.OPEN_METEO_URL).mock(
        side_effect=[httpx.Response(503), httpx.Response(200, content=raw("open_meteo.json"))]
    )
    async with httpx.AsyncClient() as c:
        fc, _ = await sources.fetch_forecast(c, BY_SLUG["berthoud-pass"])
    assert route.call_count == 2
    assert len(fc.hourly.time) == 240


@respx.mock
async def test_gives_up_after_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources, "BACKOFF_S", 0)
    respx.get(sources.CAIC_URL).respond(500)
    async with httpx.AsyncClient() as c:
        with pytest.raises(httpx.HTTPError):
            await sources.fetch_caic(c)
