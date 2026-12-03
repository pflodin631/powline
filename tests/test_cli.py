from datetime import date

import respx
from typer.testing import CliRunner

from powline import sources
from powline.cli import app
from powline.service import next_weekday

from .conftest import raw

runner = CliRunner()


def mock_all() -> None:
    respx.get(sources.CAIC_URL).respond(content=raw("caic_map_layer.json"))
    respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))
    respx.get(f"{sources.AWDB}/data").respond(content=raw("snotel_data.json"))
    respx.get(sources.OPEN_METEO_URL).respond(content=raw("open_meteo.json"))


def test_next_weekday() -> None:
    assert next_weekday("saturday", date(2026, 12, 3)) == date(2026, 12, 5)
    assert next_weekday("saturday", date(2026, 12, 5)) == date(2026, 12, 5)


def test_rank_before_sync_is_a_clean_error(env: object) -> None:
    r = runner.invoke(app, ["rank"])
    assert r.exit_code == 1 and "powline sync" in r.output


@respx.mock
def test_full_flow(env: object, monkeypatch: object) -> None:
    import powline.cli as cli

    monkeypatch.setattr(cli, "now_local", lambda: __import__("datetime").datetime(2026, 12, 3, 12))  # type: ignore[attr-defined]
    mock_all()
    r = runner.invoke(app, ["sync"])
    assert r.exit_code == 0, r.output

    r = runner.invoke(app, ["rank", "--day", "saturday"], env={"COLUMNS": "240"})
    assert r.exit_code == 0 and "Berthoud Pass" in r.output and "Cameron Pass" in r.output

    r = runner.invoke(app, ["plan", "hidden-valley", "--date", "2026-12-05", "--partner", "Alex"])
    assert r.exit_code == 0, r.output
    import os

    out = os.environ["OUTPUT_DIR"]
    md = open(f"{out}/2026-12-05-hidden-valley.md").read()
    for needle in (
        "Splitboard Package: $60.57",
        "Avalanche Package",
        "20.5",
        "+18°",
        "SOL Escape Bivy",
        "Green Subaru",
        "HARD OVERDUE ALARM: Sat 2026-12-05 14:30",
        "Poacher 32L",
    ):
        assert needle in md, needle
    gpx = open(f"{out}/2026-12-05-hidden-valley.gpx").read()
    assert gpx.count("<wpt") == 4

    r = runner.invoke(
        app, ["log", "hidden-valley", "--date", "2026-12-05"], input="Stable, 2cm storm slab\nnone\nback +15\n4\n"
    )
    assert r.exit_code == 0, r.output
    assert "Post-tour log" in open(f"{out}/2026-12-05-hidden-valley.md").read()


@respx.mock
def test_notify_unconfigured_and_configured(env: object, monkeypatch: object) -> None:
    import datetime

    import powline.cli as cli

    monkeypatch.setattr(cli, "now_local", lambda: datetime.datetime(2026, 12, 3, 12))  # type: ignore[attr-defined]
    mock_all()
    assert runner.invoke(app, ["sync"]).exit_code == 0
    r = runner.invoke(app, ["notify"])
    assert r.exit_code == 0 and "not configured" in r.output

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t0k")  # type: ignore[attr-defined]
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")  # type: ignore[attr-defined]
    tg = respx.post("https://api.telegram.org/bott0k/sendMessage").respond(json={"ok": True})
    r = runner.invoke(app, ["notify"])
    assert r.exit_code == 0 and tg.called and b"powline" in tg.calls[0].request.content

    respx.post("https://api.telegram.org/bott0k/sendMessage").respond(401)
    assert runner.invoke(app, ["notify"]).exit_code == 1
