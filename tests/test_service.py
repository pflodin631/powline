from datetime import timedelta

import httpx
import respx

from powline import sources
from powline.db import DB
from powline.scoring import EXPIRED, STALE_FORECAST, STALE_SNOTEL
from powline.service import assess_all, run_sync
from powline.zones import BY_SLUG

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
    assert all(
        db.station_known(z.slug, z.plan_a.lat, z.plan_a.lon)
        for z in (BY_SLUG["berthoud-pass"], BY_SLUG["cameron-pass"])
    )
    with respx.mock:
        respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
        respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
        respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
        stations = respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
        async with httpx.AsyncClient() as c:
            await run_sync(db, c, NOW)
        assert not stations.called


async def test_station_cache_invalidated_when_zone_moves_or_legacy_row() -> None:
    db = await _synced()
    z = BY_SLUG["berthoud-pass"]
    assert not db.station_known(z.slug, z.plan_a.lat + 0.01, z.plan_a.lon)
    db.con.execute("UPDATE stations SET zone_lat = NULL, zone_lon = NULL")  # legacy row
    assert not db.station_known(z.slug, z.plan_a.lat, z.plan_a.lon)
    with respx.mock:
        respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
        respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
        respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
        stations = respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
        async with httpx.AsyncClient() as c:
            await run_sync(db, c, NOW)
        assert stations.called
    assert db.station_known(z.slug, z.plan_a.lat, z.plan_a.lon)


def test_briefing_formats_base_and_gusts() -> None:
    from datetime import date

    from powline import briefing
    from powline.analysis import Storm, Tel
    from powline.models import CaicProps
    from powline.scoring import assess
    from powline.zones import BY_SLUG

    storm = Storm(0, 0, 8000, "steady", 20.0, 19.0, 270, 30.0, False, 0.0, 3.0, 34, 28, 11000)
    tel = Tel((0.4, 0.4, 0.4), (0.0, 0.0, 0.0), None, date(2026, 1, 3), 8.0, 2.0)
    a = assess(BY_SLUG["berthoud-pass"], CaicProps(danger_level=2), tel, storm)
    assert briefing.wind_text(a) == "19G34 mph W"
    assert briefing.snow_text(a) == '8" base (+0.4" / +0.0")'
    assert a.forecast_snow_in == 3.0 and a.max_temp_f == 28 and a.freezing_level_ft == 11000
