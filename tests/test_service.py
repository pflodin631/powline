from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from powline import briefing, sources
from powline.analysis import Storm, Tel
from powline.config import Settings
from powline.db import DB
from powline.models import CaicProps
from powline.scoring import BEYOND_CAIC, EXPIRED, NO_UNLOADED, STALE_FORECAST, STALE_SNOTEL, Assessment, assess
from powline.service import assess_all, run_sync, weekend_dates
from powline.zones import BY_SLUG

from .conftest import NOW, TOUR, raw
from .test_scoring import ENE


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
    # fresh data raises no staleness/danger alerts (fixture wind may still leave no unloaded Plan A aspect)
    assert all(set(a.alerts) <= {NO_UNLOADED} and a.caic is not None for a in rows)


async def test_expired_caic_is_missing_and_stale_data_is_flagged() -> None:
    later = NOW + timedelta(days=2)  # CAIC ratings end 2026-12-03 23:30; sync and SNOTEL are now old
    rows = assess_all(await _synced(), TOUR, later)
    for a in rows:
        assert EXPIRED in a.flags and STALE_FORECAST in a.flags
        assert a.caic is None and a.danger_label == "No CAIC rating"
        assert a.plan == ("INBOUNDS" if a.zone.gate else "NONE" if a.zone.plan_b is None else "B")  # NONE = NO TOUR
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


def _assessment(tel: Tel | None, storm: Storm, lvl: int = 2) -> Assessment:
    return assess(ENE, CaicProps(danger_level=lvl), tel, storm)


TEL8 = Tel((0.4, 0.4, 0.4), (0.0, 0.0, 0.0), None, date(2026, 1, 3), 8.0, 2.0)
# Storm positional: ..., slab, forecast_snow_in, day_peak_mph, day_wind_mph, max_temp_f, freezing_level_ft
STORM3 = Storm(0, 0, 8000, "steady", 20.0, 19.0, 270, 30.0, False, 3.0, 34, 19, 28, 11000)


def test_wind_and_fcst_and_base_formats() -> None:
    a = _assessment(TEL8, STORM3)
    assert briefing.wind_text(a) == "19G34 mph W"
    assert briefing.snow_text(a) == '8" (+0.4" / +0.0")'
    assert briefing.fcst_text(a) == '+3" fcst'
    calm = replace(STORM3, day_peak_mph=28)  # 9 mph over: no G
    assert briefing.wind_text(_assessment(TEL8, calm)) == "19 mph W"
    assert briefing.fcst_text(_assessment(TEL8, replace(STORM3, forecast_snow_in=0.4))) == ""
    assert briefing.fcst_text(_assessment(TEL8, replace(STORM3, forecast_snow_in=0.5))) == ""  # rounds to 0"
    assert briefing.fcst_text(_assessment(TEL8, replace(STORM3, forecast_snow_in=None))) == ""


def test_thin_base_flag_text() -> None:
    assert 'Thin base (8"): early-season coverage penalty -10' in _assessment(TEL8, STORM3).flags


def test_markdown_lines_and_na(env: Path) -> None:
    md = briefing.markdown(_assessment(TEL8, STORM3), date(2026, 12, 5), "", Settings())
    assert '- Base depth: 8" (2.0" SWE)' in md
    assert '- 24h forecast snow (tour day): 3.0"' in md
    assert "- Ridge wind (80 m): 19G34 mph W tour day; window mean 19, max 30;" in md
    assert "- Peak wind (tour day): 34 mph" in md
    assert "- Daytime high / freezing level: 28°F / 11,000 ft (now 8,000 ft, steady)" in md
    assert "- Freezing level:" not in md  # one freezing line, not two
    empty = Storm(0, 0, None, "steady", None, 0.0, 0, 0.0, False, None, None, None, None, None)
    md = briefing.markdown(_assessment(None, empty), date(2026, 12, 5), "", Settings())
    assert "- Base depth: n/a" in md and "- 24h forecast snow (tour day): n/a" in md
    assert "- Peak wind (tour day): n/a" in md and "- Daytime high / freezing level: n/a / n/a" in md


def test_telegram_card_shows_base() -> None:
    a = _assessment(TEL8, STORM3)
    card = briefing.telegram_text([(date(2026, 12, 5), [a])])
    assert "19G34 mph W" in card and 'Base: 8"' in card and '+3" fcst' in card  # same tour-day figure as rank
    assert "Base:" not in briefing.telegram_text([(date(2026, 12, 5), [_assessment(None, STORM3)])])


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 12, 3), [date(2026, 12, 5), date(2026, 12, 6)]),  # Thursday
        (date(2026, 12, 5), [date(2026, 12, 5), date(2026, 12, 6)]),  # Saturday
        (date(2026, 12, 6), [date(2026, 12, 6)]),  # Sunday
    ],
)
def test_weekend_dates(today: date, expected: list[date]) -> None:
    assert weekend_dates(today) == expected


async def test_sunday_caic_is_carried_forward_as_provisional() -> None:
    db = await _synced()  # fixture ratings end 2026-12-03 23:30: nothing published for Sunday yet
    sat, sun = assess_all(db, TOUR, NOW), assess_all(db, TOUR + timedelta(days=1), NOW)
    assert not any(a.caic_provisional for a in sat)
    assert all(a.caic_provisional and a.caic is not None and a.danger_label.endswith(" (est)") for a in sun)
    assert "CAIC 2 Mod (est)" in briefing.telegram_text([(TOUR, sat), (TOUR + timedelta(days=1), sun)])


def test_markdown_shows_local_beta_and_tactical_notes(env: Path) -> None:
    warm = replace(STORM3, freezing_level_ft=13000)
    md = briefing.markdown(_assessment(TEL8, warm), date(2026, 12, 5), "", Settings())
    assert f"- Local beta: {BY_SLUG['berthoud-pass'].local_beta}" in md
    assert "## Tactical notes\n- W wind loads all Plan A aspects (E/NE)" in md
    assert "- Freezing level rises above Plan A" in md


async def test_sync_survives_a_dead_source() -> None:
    db = await _synced()
    with respx.mock:
        respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
        respx.get(f"{sources.AWDB}/data").mock(side_effect=httpx.ConnectError("down"))
        respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
        async with httpx.AsyncClient() as c:
            log, failed = await run_sync(db, c, NOW)
    assert len(failed) == 1 and "SNOTEL" in failed[0]
    assert any(line.startswith("Open-Meteo") for line in log)


async def test_sync_survives_one_dead_forecast_zone() -> None:
    db = DB(":memory:")
    zs = (BY_SLUG["jones-pass"], BY_SLUG["berthoud-pass"])

    def forecast(req: httpx.Request) -> httpx.Response:  # only Jones Pass is down
        if req.url.params["latitude"].startswith(f"{zs[0].plan_a.lat:.2f}"[:5]):
            raise httpx.ConnectError("down")
        return httpx.Response(200, content=raw("open_meteo.json"))

    with respx.mock:
        respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
        respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
        respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
        respx.get(sources.OPEN_METEO_URL).mock(side_effect=forecast)
        async with httpx.AsyncClient() as c:
            log, failed = await run_sync(db, c, NOW, zs)
    assert len(failed) == 1 and failed[0].startswith("Open-Meteo forecast for")
    assert "Open-Meteo: 1 zones" in log
    assert sum(db.load_forecast(z.slug) is not None for z in zs) == 1


async def test_sync_survives_dead_caic() -> None:
    db = DB(":memory:")
    with respx.mock:
        respx.get(sources.CAIC_URL).mock(side_effect=httpx.ConnectError("down"))
        respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
        respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
        respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
        async with httpx.AsyncClient() as c:
            log, failed = await run_sync(db, c, NOW, (BY_SLUG["jones-pass"],))
    assert len(failed) == 1 and failed[0].startswith("CAIC")
    assert any(x.startswith("Open-Meteo") for x in log)


async def test_far_out_tour_day_gets_no_caic_rating() -> None:
    db = await _synced()
    near = assess_all(db, NOW.date() + timedelta(days=1), NOW)
    far = assess_all(db, NOW.date() + timedelta(days=9), NOW)
    assert all(a.caic is not None and BEYOND_CAIC not in a.flags for a in near)
    assert all(a.caic is None and BEYOND_CAIC in a.flags for a in far)
