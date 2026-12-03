from datetime import timedelta

import httpx
import respx

from powline import sources
from powline.db import DB
from powline.scoring import EXPIRED, STALE_FORECAST, STALE_SNOTEL
from powline.service import assess_all, run_sync

from .conftest import NOW, TOUR, raw


@respx.mock
async def _synced() -> DB:
    respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
    respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
    respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
    respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
    db = DB(":memory:")
    async with httpx.AsyncClient() as c:
        await run_sync(db, c, NOW)
    return db


async def test_fresh_data_has_no_alerts() -> None:
    rows = assess_all(await _synced(), TOUR, NOW)
    assert all(not a.alerts and a.caic is not None for a in rows)


async def test_expired_caic_is_missing_and_stale_data_is_flagged() -> None:
    later = NOW + timedelta(days=2)  # CAIC ratings end 2026-12-03 23:30; sync and SNOTEL are now old
    rows = assess_all(await _synced(), TOUR, later)
    for a in rows:
        assert EXPIRED in a.flags and STALE_FORECAST in a.flags
        assert a.caic is None and a.danger_label == "No CAIC rating" and a.plan == "B"
        assert a.flags[0] == EXPIRED  # warnings come first
    # fixtures only hold SNOTEL data for Berthoud Summit and Jones Pass
    assert all(STALE_SNOTEL in a.flags for a in rows if a.tel)
    assert any(a.tel for a in rows)


async def test_station_cache_skips_second_download() -> None:
    db = await _synced()
    assert all(db.station_known(z) for z in ("berthoud-pass", "cameron-pass"))
    with respx.mock:
        respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
        respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
        respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
        stations = respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
        async with httpx.AsyncClient() as c:
            await run_sync(db, c, NOW)
        assert not stations.called
