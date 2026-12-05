"""Resort gates, watch, corn, field log and trip router."""

from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

import powline.cli as cli
from powline import briefing
from powline.analysis import Tel
from powline.cli import app
from powline.config import Settings
from powline.corn import NO_SUN, corn_window
from powline.db import DB
from powline.models import CaicFeature, DayObs, Forecast, Hourly
from powline.scoring import INBOUNDS, NO_TOUR_NO_B, assess
from powline.service import GREEN_LIGHT, POWDER, run_sync, trip_regions, trip_start, watch_triggers
from powline.zones import BY_SLUG, ZONES, select_zones

from .conftest import NOW, TOUR
from .test_cli import TG, fixed_clock, mock_all  # noqa: F401
from .test_scoring import ENE, STORM, TEL, props
from .test_service import _synced

runner = CliRunner()


# --- resort gates -------------------------------------------------------------
def test_gate_falls_back_to_inbounds_with_flat_penalty() -> None:
    z = BY_SLUG["loveland-gate"]
    open_, closed, high = (assess(z, props(n), TEL, STORM) for n in (2, 3, 4))
    assert open_.plan == "A" and open_.band_m == (z.exit_elev_m, z.plan_a.elev_m)
    assert closed.plan == high.plan == "INBOUNDS" and closed.line_label == INBOUNDS and not closed.safe_aspects
    assert open_.score - closed.score == 4 and closed.score == high.score
    s = Settings()
    assert "Stay inbounds" in briefing.markdown(closed, TOUR, "", s)
    assert "Route: Stay inbounds" in briefing.checkin_sms(closed, TOUR, "", s)
    assert briefing.gpx(closed, TOUR).count("<wpt") == 1
    assert "→ stay inbounds" in "\n".join(briefing._card(1, closed))


def test_no_plan_b_non_gate_means_no_tour() -> None:
    z = replace(BY_SLUG["berthoud-pass"], plan_b=None)
    assert (a := assess(z, props(3), TEL, STORM)).plan == "NONE" and a.line_label == NO_TOUR_NO_B
    assert assess(z, props(2), TEL, STORM).band_m == (z.treeline_m, z.plan_a.elev_m)


# --- corn ---------------------------------------------------------------------
def _fc(night_f: float, day_f: float, snow_in: float = 0.0, warm_from: int = 8) -> Forecast:
    hours = [datetime(2027, 4, 10, h) for h in range(24)]
    temps = [day_f if warm_from <= t.hour <= 16 else night_f for t in hours]
    nan = [0.0] * 24
    return Forecast(
        hourly=Hourly(
            time=hours,
            snowfall=[snow_in / 24] * 24,
            precipitation=nan,
            temperature_2m=temps,
            freezing_level_height=[1000.0] * 24,
            wind_speed_80m=nan,
            wind_direction_80m=nan,
            wind_gusts_10m=nan,
        ),
        hourly_units={"freezing_level_height": "m"},
    )


def test_corn_window_by_aspect_and_cycle() -> None:
    day, ene = date(2027, 4, 10), ENE
    assert corn_window(_fc(20, 45), day, ene) == "E ~09:00–11:30"
    south = replace(ene, plan_a=replace(ene.plan_a, aspects=("S", "SW", "W", "N")))
    assert corn_window(_fc(20, 45), day, south) == "S ~10:30–13:00; SW/W ~12:00–14:30"
    assert corn_window(_fc(20, 45, warm_from=11), day, south) == "S ~11:00–13:30; SW/W ~12:00–14:30"
    north = replace(ene, plan_a=replace(ene.plan_a, aspects=("N", "NE")))
    assert corn_window(_fc(20, 45), day, north) == NO_SUN
    assert corn_window(_fc(31, 45), day, ene) is None  # no solid refreeze
    assert corn_window(_fc(20, 28), day, ene) is None  # never thaws
    assert corn_window(_fc(20, 45, snow_in=2.0), day, ene) is None  # fresh snow buries it
    assert corn_window(_fc(20, 45), day + timedelta(days=1), ene) is None  # tour day not in forecast
    a = replace(assess(ene, props(2), TEL, STORM), corn_window="E ~09:00–11:30")
    assert "Optimal corn window: E ~09:00–11:30" in a.tactical_notes
    assert "Optimal corn window: E ~09:00–11:30" in briefing.markdown(a, TOUR, "", Settings())


# --- watch --------------------------------------------------------------------
async def test_watch_powder_and_green_light_triggers() -> None:
    db = await _synced()
    zs = [BY_SLUG["berthoud-pass"], BY_SLUG["jones-pass"]]
    tours = [TOUR]
    assert {t for _, _, t, _ in watch_triggers(db, tours, NOW, zs, 0.0)} == {POWDER}
    assert watch_triggers(db, tours, NOW, zs, 99.0) == []

    feats = db.load_caic()

    def level(n: int) -> list[CaicFeature]:
        return [f.model_copy(update={"properties": f.properties.model_copy(update={"danger_level": n})}) for f in feats]

    db.save_caic(level(3), NOW - timedelta(hours=24))  # yesterday's issuance
    db.save_caic(level(2), NOW + timedelta(minutes=1))
    db.save_caic(level(2), NOW + timedelta(minutes=2))  # e.g. a `rank` auto-sync before watch runs
    triplet = db.station_for("berthoud-pass")
    assert triplet
    d = NOW.date()
    db.save_obs(triplet[0], [DayObs(day=d - timedelta(days=i), wteq=20.0 - 0.3 * i) for i in range(4)])
    hits = watch_triggers(db, tours, NOW, zs, 99.0)
    assert [(a.zone.slug, t) for _, a, t, _ in hits] == [("berthoud-pass", GREEN_LIGHT)]  # jones: SWE too low

    db.record_alert(TOUR, "berthoud-pass", GREEN_LIGHT, NOW)
    assert watch_triggers(db, tours, NOW, zs, 99.0) == []


@respx.mock
def test_watch_cli_is_silent_then_sends_once(env: Path) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    r = runner.invoke(app, ["watch", "--no-sync", "--threshold-in", "99"])
    assert r.exit_code == 0 and r.output == ""
    tg = respx.post(TG).respond(json={"ok": True})
    tg_env = {"TELEGRAM_BOT_TOKEN": "t0k", "TELEGRAM_CHAT_ID": "1"}
    r = runner.invoke(app, ["watch", "--no-sync", "--threshold-in", "0"], env=tg_env)
    assert r.exit_code == 0 and "Sent" in r.output and tg.call_count == 1
    assert "Powder dump" in tg.calls[0].request.content.decode()
    r = runner.invoke(app, ["watch", "--no-sync", "--threshold-in", "0"], env=tg_env)
    assert r.exit_code == 0 and r.output == "" and tg.call_count == 1  # deduplicated
    gates = {z.slug for z in ZONES if z.gate}
    assert not gates & {str(s) for (s,) in DB(str(env / "data" / "p.duckdb")).con.execute(
        "SELECT zone_slug FROM watch_alerts").fetchall()}  # fmt: skip


@respx.mock
def test_sync_all_includes_gates_but_plain_sync_does_not(env: Path) -> None:
    mock_all()
    gates = {z.slug for z in ZONES if z.gate}
    db = DB(str(env / "data" / "p.duckdb"))
    q = "SELECT DISTINCT zone_slug FROM forecast_runs"
    assert runner.invoke(app, ["sync", "--all"]).exit_code == 0
    assert gates <= {s for (s,) in db.con.execute(q).fetchall()}
    db.con.execute("DELETE FROM forecast_runs")
    assert runner.invoke(app, ["sync", "-r", "front-range"]).exit_code == 0
    assert not gates & {s for (s,) in db.con.execute(q).fetchall()}


@respx.mock
def test_watch_respects_max_radius_unless_all(env: Path) -> None:
    mock_all()
    assert runner.invoke(app, ["sync", "--all"]).exit_code == 0
    respx.post(TG).respond(json={"ok": True})
    tg_env = {"TELEGRAM_BOT_TOKEN": "t0k", "TELEGRAM_CHAT_ID": "1"}
    near = {z.slug for z in select_zones(39.74, -104.99, Settings().max_radius_mi)}

    def alerted() -> set[str]:
        db = DB(str(env / "data" / "p.duckdb"))
        try:
            return {str(s) for (s,) in db.con.execute("SELECT zone_slug FROM watch_alerts").fetchall()}
        finally:
            db.con.close()

    assert runner.invoke(app, ["watch", "--no-sync", "--threshold-in", "0"], env=tg_env).exit_code == 0
    assert alerted() and alerted() <= near
    assert runner.invoke(app, ["watch", "--no-sync", "--threshold-in", "0", "--all"], env=tg_env).exit_code == 0
    assert alerted() - near
    r = runner.invoke(app, ["watch", "--no-sync"], env={"MAX_RADIUS_MI": "1"})
    assert r.exit_code == 1 and "No zones within 1 mi" in r.output


# --- field log ----------------------------------------------------------------
def test_tour_log_round_trip() -> None:
    db = DB(":memory:")
    base = {"logged_at": NOW, "tour_date": TOUR, "zone_slug": "jones-pass", "plan_ridden": "B", "snow_quality": 6}
    db.save_tour_log({**base, "notes": "", "predicted_score": 54.5, "caic_level": 3, "swe_72h_in": 0.4})
    db.save_tour_log({**base, "notes": "no cache"})
    a, b = db.tour_logs()
    assert (a["id"], b["id"]) == (1, 2)
    assert a["tour_date"] == TOUR and a["predicted_score"] == 54.5 and a["caic_level"] == 3 and a["swe_72h_in"] == 0.4
    assert b["predicted_score"] is None and b["notes"] == "no cache"


# --- trip ---------------------------------------------------------------------
def test_trip_regions_group_average_peak_and_snow() -> None:
    d1, d2 = date(2026, 12, 4), date(2026, 12, 5)
    fr, sj, sj2 = BY_SLUG["berthoud-pass"], BY_SLUG["wolf-creek-pass"], BY_SLUG["molas-pass"]
    deep = replace(STORM, trailing72_in=20.0, forecast_snow_in=8.0)
    none = replace(STORM, forecast_snow_in=None)  # beyond the forecast: counts as 0
    dry = replace(STORM, trailing72_in=0.0, forward_in=0.0, forecast_snow_in=0.0)
    flat = Tel((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), None, TOUR)
    rows = [
        (d1, [assess(fr, props(4), flat, dry), assess(sj, props(2), TEL, deep), assess(sj2, props(2), TEL, none)]),
        (d2, [assess(fr, props(4), flat, dry), assess(sj, props(2), TEL, deep), assess(sj2, props(2), TEL, STORM)]),
    ]
    out = {r.region: r for r in trip_regions(rows)}
    assert set(out) == {"front-range", "san-juans"}
    s = out["san-juans"]
    assert s.peak.zone.slug == "wolf-creek-pass" and s.peak_day == d1 and s.snow_in == 16.0
    assert s.avg_score == round(sum(a.score for _, xs in rows for a in xs if a.zone.region == "san-juans") / 4, 1)
    assert trip_regions(rows)[0].region == "san-juans" and s.avg_score - out["front-range"].avg_score >= 8
    assert out["front-range"].snow_in == 0.0


def test_trip_start_defaults_to_friday() -> None:
    assert trip_start(date(2026, 12, 3)) == date(2026, 12, 4)
    assert trip_start(date(2026, 12, 5)) == date(2026, 12, 5)


@respx.mock
def test_trip_cli_renders_every_region(env: Path) -> None:
    mock_all()
    r = runner.invoke(app, ["trip", "--days", "2"], env={"COLUMNS": "240"})
    assert r.exit_code == 0, r.output
    assert all(x in r.output for x in ("front-range", "san-juans", "sawatch", "aspen", "gunnison", "vail-summit"))
    assert "Vail (Minturn" not in r.output


# --- review fixes -------------------------------------------------------------
def test_prune_drops_snapshots_older_than_a_week() -> None:
    db = DB(":memory:")
    for age in (8, 6):
        db.save_caic([], NOW - timedelta(days=age))
        db.save_forecast("jones-pass", "{}", NOW - timedelta(days=age))
    db.prune(NOW - timedelta(days=7))
    for table in ("caic_snapshot", "forecast_runs"):
        (left,) = db.con.execute(f"SELECT min(fetched_at) FROM {table}").fetchall()
        assert left == (NOW - timedelta(days=6),)


async def test_sync_prunes_with_its_own_clock() -> None:
    db = await _synced()
    db.save_caic([], NOW - timedelta(days=8))
    db.save_caic([], NOW - timedelta(hours=20))  # watch's lookback survives
    async with httpx.AsyncClient() as c, respx.mock:
        mock_all()
        await run_sync(db, c, NOW, [BY_SLUG["jones-pass"]])
    ages = {NOW - t for (t,) in db.con.execute("SELECT fetched_at FROM caic_snapshot").fetchall()}
    assert ages == {timedelta(0), timedelta(hours=20)}


def test_corn_window_never_starts_at_or_after_turnaround() -> None:
    day, z = date(2027, 4, 10), BY_SLUG["berthoud-pass"]  # turnaround 12:30
    west = replace(z, plan_a=replace(z.plan_a, aspects=("E", "W")))
    assert corn_window(_fc(20, 45), day, west) == "E ~09:00–11:30; W ~12:00–14:30"
    assert corn_window(_fc(20, 45), day, replace(west, turnaround="12:00")) == "E ~09:00–11:30"
    assert corn_window(_fc(20, 45, warm_from=13), day, west) is None  # E pushed to 13:00, W to 13:00


@respx.mock
def test_log_after_the_tour_keeps_that_days_caic(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    monkeypatch.setattr(cli, "now_local", lambda: NOW + timedelta(days=2))  # CAIC ended NOW's evening
    r = runner.invoke(app, ["log", "jones-pass", "--date", "2026-12-03", "--quality", "6"])
    assert r.exit_code == 0, r.output
    (row,) = DB(str(env / "data" / "p.duckdb")).tour_logs()
    assert row["caic_level"] is not None and row["predicted_score"] is not None


@respx.mock
def test_trip_skips_days_past_the_forecast(env: Path) -> None:
    mock_all()
    r = runner.invoke(app, ["trip", "--start", "2026-12-08", "--days", "4"], env={"COLUMNS": "240"})
    assert r.exit_code == 0, r.output
    assert "skipped: Thu 12-10, Fri 12-11" in r.output and "Tue 12-08 to Wed 12-09" in r.output
    r = runner.invoke(app, ["trip", "--start", "2026-12-10"])
    assert r.exit_code == 1 and "No forecast" in r.output


def test_exit_elev_sets_band_without_plan_b() -> None:
    z = BY_SLUG["molas-pass"]
    assert z.plan_b is None and z.exit_elev_m is not None
    assert assess(z, props(2), TEL, STORM).band_m == (z.exit_elev_m, z.plan_a.elev_m)
