from datetime import date
from pathlib import Path

import duckdb
import httpx
import pytest
import respx
import typer
from typer.testing import CliRunner

import powline.cli as cli
from powline import sources
from powline.cli import app
from powline.db import DB
from powline.service import next_weekday

from .conftest import NOW, raw

runner = CliRunner()
TG = "https://api.telegram.org/bott0k/sendMessage"


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "now_local", lambda: NOW)


def mock_all() -> None:
    respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
    respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
    respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
    respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))


def test_next_weekday() -> None:
    assert next_weekday("saturday", date(2026, 12, 3)) == date(2026, 12, 5)
    assert next_weekday("saturday", date(2026, 12, 5)) == date(2026, 12, 5)


@respx.mock
def test_rank_auto_syncs_then_uses_cache(env: Path) -> None:
    mock_all()
    r = runner.invoke(app, ["rank", "-r", "front-range"])
    assert r.exit_code == 0 and "syncing first" in r.output
    r = runner.invoke(app, ["rank", "-r", "front-range"])  # fresh cache: no second sync
    assert r.exit_code == 0 and "syncing first" not in r.output


@respx.mock
def test_rank_without_cache_and_offline_is_a_clean_error(env: Path) -> None:
    respx.get(sources.CAIC_URL).respond(status_code=500)
    r = runner.invoke(app, ["rank"])
    assert r.exit_code == 1 and "Traceback" not in r.output


@respx.mock
def test_plan_defaults_to_saturday_and_no_partner(env: Path) -> None:
    mock_all()
    r = runner.invoke(app, ["plan", "jones-pass"])
    assert r.exit_code == 0, r.output
    assert "I am touring" in (env / "out" / "2026-12-05-jones-pass.md").read_text(encoding="utf-8")


def test_export_one_zone_and_all(env: Path) -> None:
    assert runner.invoke(app, ["export", "jones-pass"]).exit_code == 0
    one = (env / "out" / "powline-jones-pass.gpx").read_text(encoding="utf-8")
    assert "Jones Pass Plan A" in one and "Berthoud" not in one
    assert runner.invoke(app, ["export", "--all"]).exit_code == 0
    all_ = (env / "out" / "powline-all.gpx").read_text(encoding="utf-8")
    assert "Berthoud Pass Plan A" in all_ and "Vail" in all_
    assert runner.invoke(app, ["export"]).exit_code != 0


def test_locked_database_is_a_clean_error(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def busy(_: str) -> DB:
        raise duckdb.IOException("Could not set lock on file")

    monkeypatch.setattr(cli, "DB", busy)
    for cmd in (["sync"], ["rank"], ["log", "jones-pass", "--date", "2026-12-05", "--quality", "5"]):
        r = runner.invoke(app, cmd)
        assert r.exit_code == 1 and "Database busy" in r.output and "Traceback" not in r.output


@respx.mock
def test_full_flow(env: Path) -> None:
    mock_all()
    r = runner.invoke(app, ["sync"])
    assert r.exit_code == 0, r.output

    r = runner.invoke(app, ["rank", "saturday"], env={"COLUMNS": "240"})
    assert r.exit_code == 0 and "Berthoud Pass" in r.output and "Cameron Pass" in r.output

    r = runner.invoke(app, ["plan", "hidden-valley", "--date", "2026-12-05", "--partner", "Alex"])
    assert r.exit_code == 0, r.output
    for needle in ("Hidden Valley (RMNP), Saturday Dec 5: score", "- Avalanche danger:", "- Safe aspects:", "- Times:"):
        assert needle in r.output, needle
    md = (env / "out" / "2026-12-05-hidden-valley.md").read_text(encoding="utf-8")
    for needle in ("Vehicle: Silver sedan", "HARD OVERDUE ALARM: Sat 2026-12-05 14:30"):
        assert needle in md, needle
    assert "checklist" not in md and "packing list" not in md
    assert (env / "out" / "2026-12-05-hidden-valley.gpx").read_text(encoding="utf-8").count("<wpt") == 2

    r = runner.invoke(app, ["log", "hidden-valley", "--date", "2026-12-05", "--quality", "7", "--notes", "wind buff"])
    assert r.exit_code == 0 and "quality 7/10, model" in r.output, r.output
    r = runner.invoke(app, ["log", "--list"], env={"COLUMNS": "240"})
    assert r.exit_code == 0 and "Hidden Valley" in r.output and "7/10" in r.output and "wind buff" in r.output
    assert runner.invoke(app, ["log", "hidden-valley", "--quality", "11"]).exit_code != 0
    assert runner.invoke(app, ["log", "hidden-valley", "--quality", "5", "--plan", "C"]).exit_code != 0


@respx.mock
def test_plan_resyncs_a_zone_missing_from_cache(env: Path) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    DB(str(env / "data" / "p.duckdb")).con.execute("DELETE FROM forecast_runs WHERE zone_slug = 'jones-pass'")
    r = runner.invoke(app, ["plan", "jones-pass", "--date", "2026-12-05", "--partner", "Alex"])
    assert r.exit_code == 0 and "syncing first" in r.output


@respx.mock
def test_stale_cache_is_flagged_on_rank(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    monkeypatch.setattr(cli, "now_local", lambda: NOW.replace(day=6))
    respx.get(sources.CAIC_URL).mock(side_effect=httpx.ConnectError("offline"))
    respx.get(f"{sources.AWDB}/data").mock(side_effect=httpx.ConnectError("offline"))
    respx.get(sources.OPEN_METEO_URL).mock(side_effect=httpx.ConnectError("offline"))
    r = runner.invoke(app, ["rank", "saturday"], env={"COLUMNS": "240"})
    assert "Forecast >12h old" in r.output and "CAIC rating expired" in r.output
    assert r.output.count("DATA NOT UP TO DATE") == 1


@respx.mock
def test_partial_sync_failure_exits_1_and_is_loud(env: Path) -> None:
    mock_all()
    respx.get(f"{sources.AWDB}/data").mock(side_effect=httpx.ConnectError("down"))
    r = runner.invoke(app, ["sync", "-r", "front-range"])
    assert r.exit_code == 1 and "DATA NOT UP TO DATE" in r.output and "SNOTEL" in r.output
    assert "Open-Meteo:" in r.output  # the other sources still ran


@respx.mock
def test_notify_message_says_when_data_is_stale(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_all()
    respx.get(f"{sources.AWDB}/data").mock(side_effect=httpx.ConnectError("down"))
    r = runner.invoke(app, ["notify", "-r", "front-range"])
    assert r.exit_code == 0 and "DATA NOT UP TO DATE" in r.output


@respx.mock
def test_notify_unconfigured_and_configured(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    r = runner.invoke(app, ["notify"])
    assert r.exit_code == 0 and "not configured" in r.output
    assert "sheltered <30° fallback (verify terrain)" in r.output

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t0k")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    tg = respx.post(TG).respond(json={"ok": True})
    r = runner.invoke(app, ["notify"])
    assert r.exit_code == 0 and tg.called and b"powline" in tg.calls[0].request.content


@respx.mock
def test_telegram_errors_never_print_the_token(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t0k")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")

    respx.post(TG).respond(401)  # httpx's own message for this error contains the full URL
    r = runner.invoke(app, ["notify"])
    assert r.exit_code == 1 and "HTTP 401" in r.output and "t0k" not in r.output

    respx.post(TG).mock(side_effect=httpx.ConnectError("cannot reach bott0k"))
    r = runner.invoke(app, ["notify"])
    assert r.exit_code == 1 and "network error" in r.output and "t0k" not in r.output


@respx.mock
def test_notify_preview_is_clean_plain_text_cards(env: Path) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    r = runner.invoke(app, ["notify"], env={"COLUMNS": "240"})
    assert "<b>" not in r.output and "<code>" not in r.output and "&lt;" not in r.output
    assert "1. " in r.output and "CAIC " in r.output and " mph " in r.output and "|" not in r.output
    assert '+0.0"' not in r.output and '-3.0"' not in r.output


@respx.mock
def test_telegram_sends_escaped_html(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t0k")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    tg = respx.post(TG).respond(json={"ok": True})
    assert runner.invoke(app, ["notify"]).exit_code == 0
    body = tg.calls[0].request.content
    assert b'"parse_mode":"HTML"' in body.replace(b" ", b"") and b"<b>1." in body and b"<30" not in body


@respx.mock
def test_outlook_table_has_no_scores_or_plans(env: Path) -> None:
    mock_all()  # no sync needed: outlook fetches live
    r = runner.invoke(app, ["outlook"], env={"COLUMNS": "200"})
    assert r.exit_code == 0, r.output
    assert "Days 5-10 snow" in r.output and "Berthoud Pass" in r.output
    assert "Plan" not in r.output.replace("no scoring", "") and "Score" not in r.output
    assert respx.calls.last.request.url.params["forecast_days"] == "10"


@respx.mock
def test_rank_and_notify_default_to_the_weekend(env: Path) -> None:
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    r = runner.invoke(app, ["rank"], env={"COLUMNS": "240"})
    assert r.exit_code == 0, r.output
    sat, sun = r.output.index("Saturday 2026-12-05"), r.output.index("Sunday 2026-12-06")
    assert sat < sun and "(est)" not in r.output[:sun] and "(est)" in r.output[sun:]
    r = runner.invoke(app, ["rank", "--date", "2026-12-06"], env={"COLUMNS": "240"})
    assert "Sunday 2026-12-06" in r.output and "Saturday" not in r.output
    r = runner.invoke(app, ["notify"], env={"COLUMNS": "240"})
    assert r.exit_code == 0 and "\nSaturday\n" in r.output and "\nSunday\n" in r.output


def test_week_and_range_days(env: Path) -> None:  # env pins today (Thursday) to 2026-12-03
    d = lambda *a: [date(2026, 12, x) for x in a]  # noqa: E731
    assert cli._days(None, None, "this") == d(3, 4, 5, 6)  # past Mon-Wed dropped
    assert cli._days(None, None, "next") == d(7, 8, 9)  # clipped at the (patched) 7-day forecast edge
    assert cli._days(None, None, "12/09") == d(7, 8, 9)
    assert cli._days(None, None, None, "12/04", "12/05") == d(4, 5)
    for bad in [
        ("fri", None, "this", None, None),
        (None, None, None, "12/04", None),
        (None, None, None, "12/05", "12/04"),
        (None, None, "12/25", None, None),
    ]:
        with pytest.raises(typer.BadParameter):
            cli._days(*bad)


def test_date_accepts_slashes(env: Path) -> None:  # env pins today to 2026-12-03
    assert cli._iso("12/05") == cli._iso("12/05/2026") == cli._iso("2026-12-05") == date(2026, 12, 5)
    assert cli._iso("01/03") == cli._iso("01-03") == date(2027, 1, 3)  # nearest year: next January
    assert cli._iso("11/20") == date(2026, 11, 20)  # recent past stays this year (log)
    assert cli._iso("02/29") == date(2028, 2, 29)  # nearest leap year
    for bad in ("12/05/26", "13/01", "12", "12/05/2026/1", "x/y", "13-01", "12-"):
        with pytest.raises(typer.BadParameter):
            cli._iso(bad)


def test_days_accepts_the_full_forecast_window(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("powline.cli.FORECAST_DAYS", 16)  # the shipped value; env pins today to 2026-12-03
    assert cli._days(None, None, None, "12/18", "12/20") == [date(2026, 12, 18)]  # day 16 kept, 17+ dropped
