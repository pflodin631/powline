from dataclasses import replace
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx
import typer
from rich.console import Console
from typer.testing import CliRunner

import powline.cli as cli
from powline import sources
from powline.analysis import Storm, Tel
from powline.briefing import ahead_text
from powline.cli import app
from powline.resorts import RESORTS, STATIONS, score_resort, select_resorts, snotel_trust
from powline.scoring import assess
from powline.zones import BY_SLUG

from .conftest import NOW, raw
from .test_scoring import STORM, TEL, props

runner = CliRunner()
WP = next(r for r in RESORTS if r.slug == "winter-park")


def names(**kw: object) -> set[str]:
    return {r.slug for r in select_resorts(**kw)}  # type: ignore[arg-type]


def test_catalog_size() -> None:
    assert len(RESORTS) == 17


def test_select_default_and_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert names() == {"winter-park", "a-basin", "copper", "eldora", "loveland", "breckenridge", "keystone"}
    monkeypatch.setenv("POWLINE_RESORT_REGION", "San Juan")
    assert names() == {"telluride", "silverton", "purgatory", "wolf-creek"}
    monkeypatch.delenv("POWLINE_RESORT_REGION")
    (tmp_path / "config.toml").write_text('default_resort_region = "northern"\n', encoding="utf-8")
    assert names() == {"steamboat"}
    assert names(region="Front Range") >= {"copper"}
    assert names(region="san-juan") == {"telluride", "silverton", "purgatory", "wolf-creek"}
    assert len(select_resorts(all_regions=True)) == 17
    assert {r.pass_type for r in select_resorts(all_regions=True, pass_filter="IKON")} == {"Ikon"}
    assert names(region="central", pass_filter="independent") == {"monarch"}


def test_select_invalid_region() -> None:
    with pytest.raises(typer.BadParameter, match="front-range, central, northern, san-juan"):
        select_resorts("moon")


def storm(**kw: float | None) -> Storm:
    base: dict[str, object] = dict(
        trailing72_in=0, forward_in=0, freezing_ft=None, freezing_trend="steady", temp_f=None, wind_mph=0,
        wind_from_deg=0, max_wind_mph=0, slab_risk=False, forecast_snow_in=0.0, day_peak_mph=5.0, max_temp_f=40,
        freezing_level_ft=8000,
    )  # fmt: skip
    return Storm(**{**base, **kw})  # type: ignore[arg-type]


def tel(swe: float, depth: float, dens: float | None, base: float) -> Tel:
    return Tel((swe / 3, swe / 2, swe), (depth / 3, depth / 2, depth), dens, date(2026, 12, 3), base, 10)


FULL = {"reported_base_in": 40.0, "lifts_open": 9.0, "lifts_total": 10.0, "runs_open": 90.0, "runs_total": 100.0}


def test_score_powder_beats_thin_base_beats_wind_hold() -> None:
    powder = score_resort(
        WP, tel(1.5, 14, 8, 40), storm(forecast_snow_in=6, max_temp_f=20), storm(forecast_snow_in=4), FULL
    )
    thin = score_resort(WP, tel(0, 0, None, 6), storm(), storm(), {**FULL, "reported_base_in": 6.0, "runs_open": 10.0})
    windy = score_resort(
        WP, tel(1.5, 14, 8, 40), storm(forecast_snow_in=6, max_temp_f=20, day_peak_mph=45), storm(), FULL
    )
    assert powder.status == "Good" and powder.score >= 70 and powder.open_pct == 90
    assert thin.score < 35 < powder.score
    assert windy.status == "WIND HOLD RISK" and windy.score <= powder.score - 15


def test_score_wet_and_breezy() -> None:
    cold = score_resort(WP, tel(1, 10, 8, 40), storm(max_temp_f=20), storm(), None)
    wet = score_resort(WP, tel(1, 10, 8, 40), storm(max_temp_f=20, freezing_level_ft=12000), storm(), None)
    breezy = score_resort(WP, tel(1, 10, 8, 40), storm(max_temp_f=20, day_peak_mph=30), storm(), None)
    assert wet.score < cold.score and breezy.status == "Breezy" and not cold.live


def test_parse_reports() -> None:
    got = sources.parse_resort_reports(raw("onthesnow.html").decode())
    assert got["winter-park-resort"] == {
        "reported_base_in": 26.5, "snow_24h_in": 3, "snow_72h_in": 9, "lifts_open": 18, "lifts_total": 24,
        "runs_open": 53, "runs_total": 171,
    }  # fmt: skip
    assert got["wolf-creek-ski-area"]["reported_base_in"] == 52
    assert got["silverton-mountain"]["reported_base_in"] is None


@respx.mock
async def test_fetch_reports_ok_and_failure() -> None:
    route = respx.get(sources.ONTHESNOW_URL).respond(content=raw("onthesnow.html"))
    assert set(await sources.fetch_co_resort_reports()) == {
        "winter-park-resort", "wolf-creek-ski-area", "silverton-mountain"
    }  # fmt: skip
    assert "Mozilla" in route.calls.last.request.headers["user-agent"]
    route.respond(status_code=500)
    assert await sources.fetch_co_resort_reports() == {}
    route.mock(side_effect=httpx.ConnectError("down"))
    assert await sources.fetch_co_resort_reports() == {}
    route.mock(side_effect=None, return_value=httpx.Response(200, content=b"<html>nothing</html>"))
    with pytest.raises(ValueError, match="no resorts parsed"):
        await sources.fetch_co_resort_reports()


def mock_resorts(reports: bool = True) -> None:
    respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
    respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
    r = respx.get(sources.ONTHESNOW_URL)
    r.respond(content=raw("onthesnow.html")) if reports else r.respond(status_code=503)


@pytest.fixture
def wide(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "now_local", lambda: NOW)
    monkeypatch.setattr(cli, "console", Console(width=250))


@respx.mock
def test_cli_default_region_table(env: Path, wide: None) -> None:
    mock_resorts()
    r = runner.invoke(app, ["resorts"])
    assert r.exit_code == 0, r.output
    assert "Winter Park" in r.output and "Telluride" not in r.output and "Region  " not in r.output
    assert "Region: front-range (use --region <name> or --all for statewide)" in r.output
    assert "335:CO:SNTL" in r.output and "live from OnTheSnow for 1/7" in r.output
    assert "Saturday 2026-12-05" in r.output and "Sunday 2026-12-06" in r.output


@respx.mock
def test_cli_all_adds_region_and_falls_back(env: Path, wide: None) -> None:
    mock_resorts(reports=False)
    r = runner.invoke(app, ["resorts", "--all", "--pass", "Epic", "--date", "2026-12-05", "--days", "1"])
    assert r.exit_code == 0, r.output
    assert "Region" in r.output and "san-juan" in r.output and "Telluride" in r.output and "Winter Park" not in r.output
    assert "SNOTEL-only fallback" in r.output
    assert runner.invoke(app, ["resorts", "-r", "mars"]).exit_code == 2


def test_cli_no_sync_without_cache(env: Path, wide: None) -> None:
    r = runner.invoke(app, ["resorts", "--no-sync"])
    assert r.exit_code == 1 and "Traceback" not in r.output


# ---- edge cases -------------------------------------------------------------------------------------------------
def test_score_boundaries() -> None:
    def sc(dens: float = 8, tmax: float = 20, peak: float = 5, fl: float = 8000, base: float = 40) -> tuple[float, str]:
        a = score_resort(
            WP,
            tel(1, 10, dens, base),
            storm(max_temp_f=tmax, day_peak_mph=peak, freezing_level_ft=fl),
            storm(),
            FULL | {"reported_base_in": base},
        )
        return a.score, a.status

    smoke, _ = sc()
    assert (
        sc(dens=9)[0] == smoke and smoke - 10 < sc(dens=10.5)[0] < smoke and sc(dens=12)[0] == smoke - 10
    )  # cold ramp
    assert sc(tmax=28)[0] == smoke and smoke - 10 < sc(tmax=29.5)[0] < smoke and sc(tmax=31)[0] == smoke - 10
    assert sc(peak=39.9)[1] == "Breezy" and sc(peak=40)[1] == "WIND HOLD RISK"  # winter-park holds at 40
    assert sc(peak=24.9)[1] == "Good" and sc(peak=25)[1] == "Breezy"
    mid_ft = WP.mid_elev_m * 3.28084
    assert sc(fl=mid_ft - 1000)[0] == smoke and sc(fl=mid_ft + 1500)[0] == smoke - 5  # ramp; halved with no snow
    assert smoke - 5 < sc(fl=mid_ft + 100)[0] < smoke
    assert sc(base=24)[0] == smoke and sc(base=23)[0] < smoke  # thin below 24"
    assert sc(base=0.1)[0] < sc(base=12)[0]


def test_wind_hold_uses_each_resorts_threshold() -> None:
    silverton = next(r for r in RESORTS if r.slug == "silverton")  # holds at 45
    a = score_resort(silverton, None, storm(day_peak_mph=44), storm(), None)
    b = score_resort(silverton, None, storm(day_peak_mph=45), storm(), None)
    assert (a.status, b.status) == ("Breezy", "WIND HOLD RISK")


def test_score_clamped_and_missing_data() -> None:
    huge = score_resort(
        WP, tel(9, 60, 6, 90), storm(forecast_snow_in=40, max_temp_f=10), storm(forecast_snow_in=30), FULL
    )
    awful = score_resort(WP, None, storm(day_peak_mph=80, freezing_level_ft=14000), None, {"reported_base_in": 1.0})
    assert huge.score == 100 and awful.score == 0
    none = score_resort(WP, None, None, None, None)  # nothing synced at all: no crash, no invented numbers
    assert none.snow72_in is None and none.fcst24_in is None and none.peak_wind_mph is None and none.status == "Good"
    dead = score_resort(
        WP, Tel((0.1, 0.2, 0.3), (None, None, None), None, date(2026, 12, 3), None, 10), storm(), storm(), None
    )
    assert dead.snow72_in is None  # SWE-only station: unmeasured depth is "-", not 0
    settled = score_resort(
        WP, tel(-0.3, -3, None, 30), storm(), storm(), None
    )  # settling snowpack never lowers the score
    assert (
        settled.snow72_in == 0
        and settled.score == score_resort(WP, None, storm(), storm(), {"reported_base_in": 30.0}).score
    )


def test_open_pct_prefers_runs_then_lifts() -> None:
    runs = score_resort(
        WP, None, storm(), storm(), {"runs_open": 50.0, "runs_total": 100.0, "lifts_open": 1.0, "lifts_total": 10.0}
    )
    lifts = score_resort(WP, None, storm(), storm(), {"lifts_open": 1.0, "lifts_total": 10.0})
    zero = score_resort(WP, None, storm(), storm(), {"runs_open": 0.0, "runs_total": 0.0})  # no div by zero
    assert (runs.open_pct, lifts.open_pct, zero.open_pct) == (50, 10, None)


def test_parse_reports_garbage_and_partial() -> None:
    assert sources.parse_resort_reports("") == {}
    assert sources.parse_resort_reports("<html>no table</html>") == {}
    link = '<td><a href="/colorado/vail/skireport">Vail</a></td>'
    assert sources.parse_resort_reports(f"<tr>{link}<td>-</td></tr>") == {}  # too few cells: skipped, no crash
    got = sources.parse_resort_reports(f"<tr>{link}{'<td>-</td>' * 6}</tr>")["vail"]
    assert got["reported_base_in"] is None and got["snow_24h_in"] is None


def test_db_reports_roundtrip_and_prune() -> None:
    from datetime import timedelta

    from powline.db import DB

    db = DB(":memory:")
    old, new = NOW - timedelta(days=8), NOW - timedelta(hours=1)
    rep = {
        "reported_base_in": 20.0,
        "snow_24h_in": None,
        "snow_72h_in": 5.0,
        "lifts_open": 1.0,
        "lifts_total": 2.0,
        "runs_open": 3.0,
        "runs_total": 4.0,
    }
    db.save_reports({"vail": rep | {"reported_base_in": 1.0}, "keystone": rep}, old)
    db.save_reports({"vail": rep}, new)
    assert db.load_report("vail") == rep  # newest wins
    assert db.load_report("nowhere") is None
    db.prune(NOW - timedelta(days=7))
    assert db.load_report("keystone") is None and db.load_report("vail") == rep


@respx.mock
async def test_sync_resorts_only_selected_and_survives_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sources, "BACKOFF_S", 0)
    import powline.db as dbm
    from powline.resorts import sync_resorts

    snotel = respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
    meteo = respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
    respx.get(sources.ONTHESNOW_URL).respond(content=raw("onthesnow.html"))
    db = dbm.DB(":memory:")
    sj = select_resorts("san-juan")
    async with httpx.AsyncClient() as c:
        log, failed = await sync_resorts(db, c, NOW, sj)
    assert failed == [] and meteo.call_count == 4 and len(log) == 3
    assert {r.url.params["elevation"] for r in (call.request for call in meteo.calls)} == {"3350", "3650", "3150"}
    triplets = snotel.calls.last.request.url.params["stationTriplets"].split(",")
    assert sorted(triplets) == sorted({i for r in sj for i in r.snotel_ids})  # nothing from other regions

    # SNOTEL + one forecast fail, OnTheSnow down: failures reported, the rest still saved, no exception
    snotel.respond(status_code=500)
    flaky = {str(r.lat) for r in sj[:2]}
    meteo.mock(
        side_effect=lambda req: httpx.Response(
            500 if req.url.params["latitude"] in flaky else 200, content=raw("open_meteo.json")
        )
    )
    respx.get(sources.ONTHESNOW_URL).respond(status_code=503)
    async with httpx.AsyncClient() as c:
        log, failed = await sync_resorts(db, c, NOW, sj)
    assert any("SNOTEL" in f for f in failed) and sum("Open-Meteo forecast" in f for f in failed) == 2
    assert not any("OnTheSnow" in f for f in failed)  # best effort: silent
    respx.get(sources.ONTHESNOW_URL).respond(content=b"<html>redesigned</html>")
    async with httpx.AsyncClient() as c:
        _, failed = await sync_resorts(db, c, NOW, sj)
    assert any("OnTheSnow" in f for f in failed)


def test_config_file_edge_cases(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text("not [valid toml", encoding="utf-8")
    assert names() >= {"copper"}  # broken file falls back to front-range
    cfg.write_text("default_resort_region = 5\n", encoding="utf-8")
    assert names() >= {"copper"}  # wrong type ignored
    cfg.write_text('default_resort_region = "central"\n', encoding="utf-8")
    assert names() == {"vail", "beaver-creek", "aspen-snowmass", "crested-butte", "monarch"}
    monkeypatch.setenv("POWLINE_RESORT_REGION", "")  # empty env var is ignored
    assert "vail" in names()
    monkeypatch.setenv("POWLINE_RESORT_REGION", "northern")
    assert names() == {"steamboat"} and names(region="central") != {"steamboat"}  # flag beats env
    monkeypatch.setenv("POWLINE_RESORT_REGION", "bogus")
    with pytest.raises(typer.BadParameter):
        select_resorts()
    assert len(select_resorts(all_regions=True)) == 17  # --all ignores a bad default
    for spelling in ("SAN JUAN", " san_juan ", "San-Juan"):
        assert names(region=spelling) == names(region="san-juan")
    with pytest.raises(typer.BadParameter, match="ikon, epic, independent"):
        select_resorts("northern", pass_filter="mountain")
    assert select_resorts("northern", pass_filter="epic") == []


def test_catalog_integrity() -> None:
    assert len({r.slug for r in RESORTS}) == 17 and len({r.onthesnow_slug for r in RESORTS}) == 17
    assert {r.region for r in RESORTS} == {"front-range", "central", "northern", "san-juan"}
    assert {r.pass_type for r in RESORTS} == {"Ikon", "Epic", "Independent"}
    assert all(r.mid_elev_m < r.summit_elev_m and all(i.endswith(":CO:SNTL") for i in r.snotel_ids) for r in RESORTS)
    assert (WP.lat, WP.lon, WP.wind_hold_mph, WP.snotel_ids) == (39.8742, -105.7745, 40, ("335:CO:SNTL", "551:CO:SNTL"))


@respx.mock
def test_cli_edge_cases(env: Path, wide: None) -> None:
    mock_resorts()
    assert runner.invoke(app, ["resorts", "--pass", "gold"]).exit_code == 2
    assert runner.invoke(app, ["resorts", "--days", "0"]).exit_code == 2
    assert runner.invoke(app, ["resorts", "--days", "17"]).exit_code == 2
    assert runner.invoke(app, ["resorts", "--date", "2026-11-01"]).exit_code == 2  # before the forecast
    assert runner.invoke(app, ["resorts", "--date", "2027-03-01"]).exit_code == 2  # beyond it
    assert runner.invoke(app, ["resorts", "--date", "garbage"]).exit_code == 2
    assert runner.invoke(app, ["resorts", "-r", "northern", "--pass", "epic"]).exit_code == 1  # empty selection
    r = runner.invoke(app, ["resorts", "--date", "12/05", "--days", "5"])  # clipped to the (patched) 7-day forecast
    assert r.exit_code == 0 and r.output.count("Colorado resorts:") == 5, r.output
    r = runner.invoke(app, ["resorts", "--no-sync", "--date", "2026-12-05", "--days", "1"])  # cache from the run above
    assert r.exit_code == 0 and r.output.count("Colorado resorts:") == 1
    r = runner.invoke(app, ["resorts", "--all", "--no-sync", "--date", "2026-12-05", "--days", "1"])
    assert r.exit_code == 0 and "10 resort(s) not shown: no cached forecast" in r.output  # uncached ones said so
    r = runner.invoke(app, ["resorts", "-r", "Central", "--no-sync", "--date", "2026-12-05", "--days", "1"])
    assert r.exit_code == 1 and "No cached resort forecasts" in r.output and "Traceback" not in r.output


@respx.mock
def test_cli_sync_failure_banner_and_synced_once(env: Path, wide: None) -> None:
    respx.get(f"{sources.AWDB}/data").respond(status_code=500)
    respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))
    respx.get(sources.ONTHESNOW_URL).respond(status_code=500)
    r = runner.invoke(app, ["resorts", "--date", "2026-12-05", "--days", "1"])
    assert r.exit_code == 0 and "DATA NOT UP TO DATE" in r.output and "SNOTEL snow depth/SWE" in r.output
    assert "SNOTEL-only fallback" in r.output and "Winter Park" in r.output  # still renders
    before = respx.calls.call_count
    runner.invoke(app, ["resorts", "--date", "2026-12-05", "--days", "1"])
    assert respx.calls.call_count == before  # fresh cache: no network


def test_cli_narrow_terminal_keeps_one_line_rows(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "now_local", lambda: NOW)
    monkeypatch.setattr(cli, "console", Console(width=70, legacy_windows=False))
    with respx.mock:
        mock_resorts()
        r = runner.invoke(app, ["resorts", "--date", "2026-12-05", "--days", "1"])
    rows = [x for x in r.output.splitlines() if x.startswith("│")]
    assert r.exit_code == 0 and len(rows) == 7  # no_wrap: each resort stays on one line


@respx.mock
def test_rank_all_mixes_resorts_and_zones_and_gates_are_opt_in(env: Path, wide: None) -> None:
    mock_resorts()
    respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
    respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
    r = runner.invoke(app, ["rank-all", "--date", "2026-12-05", "--all"])
    assert r.exit_code == 0, r.output
    assert "Resort " in r.output and "Backcountry" in r.output and "Winter Park" in r.output
    gate = next(z for z in cli._catalog() if z.gate)
    assert gate.name not in r.output
    r = runner.invoke(app, ["rank-all", "--date", "2026-12-05", "--all", "--gates"])
    assert r.exit_code == 0, r.output
    assert gate.name in r.output


def test_observed_snow_goes_stale_and_sources_are_averaged() -> None:
    rep = {**FULL, "snow_72h_in": 8.0}
    now, later = (score_resort(WP, tel(0, 0, None, 40), storm(days_out=d), storm(), rep).score for d in (0, 4))
    assert now > later  # 4 days out: the observed 72h snow no longer counts
    mean = score_resort(WP, tel(0, 6, None, 40), storm(), storm(), rep)
    outlier = score_resort(WP, tel(0, 0, None, 40), storm(), storm(), {**FULL, "snow_72h_in": 31.0})
    assert (
        mean.snow72_in == 7.0 and outlier.score == score_resort(WP, tel(0, 0, None, 40), storm(), storm(), FULL).score
    )


def test_wind_is_a_ramp_not_a_cliff() -> None:
    s = [score_resort(WP, None, storm(day_peak_mph=p), storm(), FULL).score for p in (19, 25, 30, 35, 39, 40)]
    assert s[0] > s[1] > s[2] > s[3] > s[4] > s[5] and s[0] - s[5] == 20


def test_snotel_trust_falls_with_distance_and_elevation_gap() -> None:
    near, far = snotel_trust(WP, "335:CO:SNTL"), snotel_trust(WP, "551:CO:SNTL")  # 8 km vs 74 km away
    assert far == 0.2 and 0.5 < near < 0.9 and snotel_trust(WP, "nope") == 0.5
    rep = {**FULL, "snow_72h_in": 8.0}
    hi, lo = (score_resort(WP, tel(0, 4, None, 40), storm(), storm(), rep, t).snow72_in for t in (0.9, 0.2))
    assert hi == 4.4 and lo == 7.2  # more trust in SNOTEL pulls the blend toward its 4"


def test_poor_snotel_proxy_does_not_veto_a_big_resort_report() -> None:
    rep = {**FULL, "snow_72h_in": 20.0}
    far = score_resort(WP, tel(0, 0, None, 40), storm(), storm(), rep, 0.2)
    assert far.snow72_in == 16.0  # 0.2 * 0 + 0.8 * 20, not the SNOTEL 0


def test_warm_penalty_ramps_with_forecast_snow_not_a_cliff() -> None:
    def score(snow: float, fl: float) -> float:
        today = storm(forecast_snow_in=snow, freezing_level_ft=fl)
        return score_resort(WP, tel(1, 10, 8, 40), today, storm(), None).score

    def penalty(snow: float) -> float:
        return score(snow, 8000) - score(snow, 20000)

    assert penalty(0.0) == pytest.approx(5, abs=0.2) and penalty(0.5) == pytest.approx(7.5, abs=0.2)
    assert penalty(1.0) == pytest.approx(10, abs=0.2)


def test_every_resort_snotel_station_has_coordinates() -> None:
    assert {i for r in RESORTS for i in r.snotel_ids} <= STATIONS.keys()


def test_ahead_text_far_out_tour_is_not_labelled_next_hours() -> None:
    assert "next" in ahead_text(storm(days_out=1)) and "48h before the tour" in ahead_text(storm(days_out=2))


def test_forecast_snow_before_the_tour_day_counts_and_zone_snow_goes_stale() -> None:
    base = score_resort(WP, tel(0, 0, None, 40), storm(), storm(), FULL).score
    assert score_resort(WP, tel(0, 0, None, 40), storm(prev24_in=4.0), storm(), FULL).score == pytest.approx(base + 4)

    zone = BY_SLUG["berthoud-pass"]
    fresh_, stale = (assess(zone, props(2), TEL, replace(STORM, days_out=d)).score for d in (0, 4))
    assert fresh_ > stale
