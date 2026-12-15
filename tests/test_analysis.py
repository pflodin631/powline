import json
import math
from datetime import date, datetime, timedelta

from powline.analysis import angle_diff, compass, match_caic, snotel_summary, storm_summary, wind_aspects
from powline.models import CaicFeature, DayObs, Forecast, Hourly
from powline.zones import ZONES

from .conftest import NOW, TOUR, raw


def test_every_zone_matches_a_live_polygon() -> None:
    feats = [
        CaicFeature.model_validate(f)
        for f in json.loads(raw("caic_map_layer.json"))["features"]
        if f["properties"]["center_id"] == "CAIC"
    ]
    for z in ZONES:
        hit = match_caic(feats, z.plan_a.lon, z.plan_a.lat)
        assert hit is not None, z.slug
    assert match_caic(feats, -80.0, 25.0) is None


def test_snotel_deltas() -> None:
    d = date(2026, 12, 2)
    obs = [DayObs(day=d - timedelta(days=n), wteq=2.0 - 0.5 * n, snwd=20 - 6 * n) for n in range(4)]
    t = snotel_summary(obs)
    assert t and t.swe == (0.5, 1.0, 1.5) and t.depth == (6, 12, 18)
    assert t.density_pct == round(100 * 1.5 / 18, 1)
    assert snotel_summary([]) is None


def test_snotel_depth_only_station_still_gives_base() -> None:
    d = date(2026, 12, 2)
    t = snotel_summary([DayObs(day=d - timedelta(days=1), snwd=7.0), DayObs(day=d, snwd=8.0)])
    assert t and t.base_depth_in == 8.0 and t.base_swe_in is None and t.swe == (None, None, None)


def test_snotel_swe_deltas_survive_depth_only_latest_day() -> None:
    d = date(2026, 12, 2)
    obs = [DayObs(day=d - timedelta(days=k), wteq=10.0 - 0.5 * k, snwd=40.0 - k) for k in range(1, 5)]
    t = snotel_summary([*obs, DayObs(day=d, snwd=42.0)])
    # SWE deltas anchor on the newest WTEQ day (d-1), depth deltas on d
    assert t and t.swe == (0.5, 1.0, 1.5) and t.depth == (3.0, 4.0, 5.0) and t.as_of == d
    assert t.density_pct is None  # SWE and depth windows are a day apart


def test_snotel_dead_swe_sensor_gives_no_swe_deltas() -> None:
    d = date(2026, 12, 2)
    old = [DayObs(day=d - timedelta(days=k), wteq=10.0 - 0.5 * k, snwd=40.0 - k) for k in range(5, 9)]
    depth = [DayObs(day=d - timedelta(days=k), snwd=42.0 - k) for k in range(5)]
    t = snotel_summary([*old, *depth])
    assert t and t.swe == (None, None, None) and t.depth == (1.0, 2.0, 3.0) and t.base_swe_in is None


def test_snotel_dead_depth_sensor_gives_no_base_depth() -> None:
    d = date(2026, 12, 2)
    old = [DayObs(day=d - timedelta(days=k), wteq=10.0 - 0.5 * k, snwd=40.0 - k) for k in range(5, 9)]
    swe = [DayObs(day=d - timedelta(days=k), wteq=10.0 - 0.5 * k) for k in range(5)]
    t = snotel_summary([*old, *swe])
    assert t and t.depth == (None, None, None) and t.swe == (0.5, 1.0, 1.5)
    assert t.base_depth_in is None and t.base_swe_in == 10.0 and t.density_pct is None


def test_compass_and_wind_loading() -> None:
    assert compass(263) == "W" and compass(359) == "N" and angle_diff(350, 10) == 20
    lee, scoured = wind_aspects(20, 270)  # west wind loads east-facing slopes
    assert {"E", "NE", "SE"} == lee and "W" in scoured
    assert wind_aspects(5, 270) == (set(), set())


def test_storm_summary_on_recorded_forecast() -> None:
    fc = Forecast.model_validate_json(raw("open_meteo.json"))
    s = storm_summary(fc, NOW, TOUR)
    assert s.trailing72_in == 4.8 and s.forward_in == 2.6  # the 48h before tour-day 16:00
    assert s.forward_h == 48 and storm_summary(fc, NOW + timedelta(hours=24), TOUR).forward_h == 28  # Fri noon-Sat 16h
    assert compass(s.wind_from_deg) == "W" and s.max_wind_mph > 25


def _flat(n: int = 12, **over: list[float]) -> Forecast:
    t0 = NOW - timedelta(hours=6)
    base: dict[str, list[float]] = {
        k: [0.0] * n
        for k in (
            "snowfall",
            "precipitation",
            "temperature_2m",
            "freezing_level_height",
            "wind_speed_80m",
            "wind_direction_80m",
            "wind_gusts_10m",
        )
    }
    base.update(over)
    return Forecast(hourly=Hourly(time=[t0 + timedelta(hours=i) for i in range(n)], **base))


def test_slab_risk_needs_wind_with_snow() -> None:
    windy = [30.0] * 12
    assert not storm_summary(_flat(wind_speed_80m=windy), NOW, TOUR).slab_risk
    snowing = [0.0] * 3 + [0.1] * 3 + [0.0] * 6
    assert storm_summary(_flat(wind_speed_80m=windy, snowfall=snowing), NOW, TOUR).slab_risk
    assert not storm_summary(_flat(wind_speed_80m=[20.0] * 12, snowfall=snowing), NOW, TOUR).slab_risk


def test_null_hours_become_nan_not_zero() -> None:
    keys = ("snowfall", "precipitation", "temperature_2m", "freezing_level_height")
    keys += ("wind_speed_80m", "wind_direction_80m", "wind_gusts_10m")
    hourly = {"time": ["2026-11-30T00:00", "2026-11-30T01:00"], **{k: [1.0, None] for k in keys}}
    fc = Forecast.model_validate_json(json.dumps({"hourly": hourly}))
    # Open-Meteo sends null for missing hours: they must become NaN (skipped by analysis), not 0.0
    assert fc.hourly.temperature_2m[0] == 1.0 and math.isnan(fc.hourly.temperature_2m[1])
    assert fc.hourly.time[1] == datetime(2026, 11, 30, 1, 0)


def test_tour_day_outside_forecast_is_none_not_zero() -> None:
    from powline.models import Forecast

    fc = Forecast.model_validate_json(raw("open_meteo.json"))
    far = storm_summary(fc, NOW, date(2027, 1, 1))
    assert far.forecast_snow_in is None and far.day_peak_mph is None and far.day_wind_mph is None
    near = storm_summary(fc, NOW, TOUR)
    assert near.forecast_snow_in is not None and near.day_wind_mph is not None
    assert near.day_peak_mph is not None and near.day_peak_mph >= near.day_wind_mph


def test_far_out_tour_day_ignores_wind_from_days_before_it() -> None:
    # 14 days of hourly data: a gale with snow on day 1 must not flag slab risk for a tour on day 12
    n = 24 * 14
    gale = [40.0] * 24 + [5.0] * (n - 24)
    snow = [0.1] * 24 + [0.0] * (n - 24)
    fc = _flat(n=n, wind_speed_80m=gale, snowfall=snow)
    assert storm_summary(fc, NOW, NOW.date()).slab_risk
    far = storm_summary(fc, NOW, NOW.date() + timedelta(days=12))
    assert not far.slab_risk and far.wind_mph == 5.0
