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
from powline.cli import app
from powline.resorts import RESORTS, score_resort, select_resorts

from .conftest import NOW, raw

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
    (tmp_path / "config.toml").write_text('default_resort_region = "northern"\n')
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
    assert powder.status == "Good" and powder.score >= 75 and powder.open_pct == 90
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
        "reported_base_in": 21, "snow_24h_in": None, "snow_72h_in": 12, "lifts_open": 9, "lifts_total": 24,
        "runs_open": 21, "runs_total": 171,
    }  # fmt: skip
    assert got["wolf-creek-ski-area"]["reported_base_in"] == 50


@respx.mock
async def test_fetch_reports_ok_and_failure() -> None:
    route = respx.get(sources.ONTHESNOW_URL).respond(content=raw("onthesnow.html"))
    assert set(await sources.fetch_co_resort_reports()) == {"winter-park-resort", "wolf-creek-ski-area"}
    assert "Mozilla" in route.calls.last.request.headers["user-agent"]
    route.respond(status_code=500)
    assert await sources.fetch_co_resort_reports() == {}
    route.mock(side_effect=httpx.ConnectError("down"))
    assert await sources.fetch_co_resort_reports() == {}
    route.respond(content=b"<html>nothing</html>")
    assert await sources.fetch_co_resort_reports() == {}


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
