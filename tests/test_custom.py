import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import respx
from typer.testing import CliRunner

import powline.cli as cli
from powline import briefing, sources
from powline.cli import app, terrain_warnings
from powline.config import Settings
from powline.scoring import NO_RATING_RECON, NO_TOUR_NO_RATING, RECON, assess
from powline.zones import BY_SLUG, Spot, Zone, all_zones, load_custom, zone_toml, zones_file

from .conftest import NOW, TOUR, raw
from .test_cli import mock_all
from .test_scoring import STORM, TEL, props

runner = CliRunner()
A = (39.80355, -105.79124)  # Berthoud Plan A: inside a CAIC polygon in the fixture
RECON_ZONE = Zone(
    slug="meadow", name="Trailhead Meadow", region="front-range", summit_m=3400, aspects=("N",),
    plan_a=Spot("Trailhead Meadow N slope", *A, 3400, (22, 22), ("N",)), approach_mi=0.5, flat_exit_mi=0.0,
    fall_line=6, sheltered_b=False, turnaround="12:30", parking="", verified=True, recon=True,
)  # fmt: skip


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "now_local", lambda: NOW)


def plane(slope_deg: float, downhill_deg: float, top_m: float = 3600.0) -> None:
    """Mock EPQS as a tilted plane through A that falls at slope_deg toward downhill_deg."""
    grade = math.tan(math.radians(slope_deg))

    def elev(req: httpx.Request) -> httpx.Response:
        north = (float(req.url.params["y"]) - A[0]) * 111_320
        east = (float(req.url.params["x"]) - A[1]) * 111_320 * math.cos(math.radians(A[0]))
        drop = grade * (east * math.sin(math.radians(downhill_deg)) + north * math.cos(math.radians(downhill_deg)))
        return httpx.Response(200, json={"value": str(top_m - drop)})

    respx.get(sources.EPQS_URL).mock(side_effect=elev)
    respx.get(f"{sources.AWDB}/stations").respond(content=raw("snotel_stations.json"))


def test_custom_zones_load_and_merge_after_the_catalog() -> None:
    zones_file().write_text(zone_toml(RECON_ZONE), encoding="utf-8")
    zs = all_zones()
    assert zs[-1] == replace(RECON_ZONE, custom=True) and len(zs) == len(BY_SLUG) + 1


@pytest.mark.parametrize(
    ("text", "why"),
    [("[[zone]]\nslug = 'x'\n", "validation"), ("[[zone\n", "Expected"), (zone_toml(BY_SLUG["berthoud-pass"]), "slug")],
)
def test_bad_custom_zones_file_names_the_file(text: str, why: str, env: Path) -> None:
    zones_file().write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=why) as e:
        all_zones()
    assert str(zones_file()) in str(e.value)
    r = runner.invoke(app, ["rank"])
    assert r.exit_code == 1 and "Bad custom zones file" in r.output and "Traceback" not in r.output


def test_missing_custom_file_is_empty(tmp_path: Path) -> None:
    assert load_custom(tmp_path / "nope.toml") == ()


@respx.mock
def test_add_measures_slope_and_aspect_and_saves(env: Path) -> None:
    plane(33, 90)  # falls east at 33°
    r = runner.invoke(
        app, ["add", "--name", "Test Bowl", "--plan-a", f"{A[0]},{A[1]}", "--approach-mi", "2", "--beta", 'say "hi"']
    )
    assert r.exit_code == 0, r.output
    assert "Plan A: E-facing, 33°, 11,811 ft" in r.output and "SNOTEL: " in r.output and "⚠" not in r.output
    z = {z.slug: z for z in all_zones()}["test-bowl"]
    assert z.custom and z.region == "front-range" and z.plan_a.slope_deg == (33, 33) and z.aspects == ("E",)
    assert z.plan_a.elev_m == 3600 and z.plan_b is None and z.approach_mi == 2 and z.local_beta == 'say "hi"'
    r = runner.invoke(app, ["add", "--name", "test bowl", "--plan-a", f"{A[0]},{A[1]}"])
    assert r.exit_code == 2 and "taken" in r.output


@respx.mock
def test_add_warns_on_mellow_plan_a_and_high_plan_b(env: Path) -> None:
    plane(20, 0)  # north-facing 20° at 3600 m, above Front Range treeline
    b = f"{A[0] - 0.001},{A[1]}"  # 111 m south: uphill, so higher still
    args = ["add", "--name", "Low Angle", "--plan-a", f"{A[0]},{A[1]}", "--plan-b", b]
    r = runner.invoke(app, args, env={"COLUMNS": "300"})
    assert r.exit_code == 1 and not zones_file().exists(), r.output  # not a terminal: warn, save nothing
    assert "under 28°: use --recon" in r.output and "at or above the front-range treeline" in r.output


@respx.mock
def test_add_interactive_prompts_and_declining_a_warning(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "sys", SimpleNamespace(stdin=SimpleNamespace(isatty=lambda: True)))
    plane(20, 0)
    # name, Plan A, Plan B (blank), region (default), approach, flat exit, beta, then "n" to "Save anyway?"
    answers = f"Low Bowl\n{A[0]},{A[1]}\n\n\n2\n0.5\nnice trees\nn\n"
    r = runner.invoke(app, ["add"], input=answers, env={"COLUMNS": "300"})
    assert r.exit_code == 1 and "under 28°" in r.output and "Save anyway?" in r.output, r.output
    assert "Region [front-range]" in r.output and not zones_file().exists()
    r = runner.invoke(app, ["add"], input=answers.removesuffix("n\n") + "y\n", env={"COLUMNS": "300"})
    z = {z.slug: z for z in all_zones()}["low-bowl"]
    assert r.exit_code == 0 and z.plan_b is None
    assert (z.approach_mi, z.flat_exit_mi, z.local_beta) == (2, 0.5, "nice trees")


def test_add_rejects_brackets_in_names() -> None:
    r = runner.invoke(app, ["add", "--name", "Bowl [N]", "--plan-a", f"{A[0]},{A[1]}"])
    assert r.exit_code == 2 and "square brackets" in r.output


@respx.mock
def test_add_outside_epqs_coverage_saves_nothing(env: Path) -> None:
    respx.get(sources.EPQS_URL).respond(text="Invalid or missing input parameters.")
    r = runner.invoke(app, ["add", "--name", "Ocean", "--plan-a", "30,-140"])
    assert r.exit_code == 1 and "no elevation" in r.output and not zones_file().exists()


def test_terrain_warnings() -> None:
    a = BY_SLUG["berthoud-pass"]
    assert terrain_warnings(a) == []
    cliff = replace(a, plan_a=replace(a.plan_a, slope_deg=(48, 48)))
    assert "over 45°" in terrain_warnings(cliff)[0]
    assert "avalanche terrain" in terrain_warnings(replace(RECON_ZONE, plan_a=replace(a.plan_a, slope_deg=(32, 32))))[0]
    assert terrain_warnings(RECON_ZONE) == []
    steep_b = replace(a, plan_b=replace(a.plan_b or a.plan_a, slope_deg=(31, 31), elev_m=3000))
    assert terrain_warnings(steep_b) == ["Plan B measures 31°: Plan B must stay under 30°."]


def test_recon_shows_conditions_without_plan_advice() -> None:
    a = assess(RECON_ZONE, props(3), TEL, STORM)
    assert a.plan == "RECON" and a.line_label == RECON and a.tactical_notes == ()
    out = briefing.summary(a, TOUR) + briefing.markdown(a, TOUR, "", Settings()) + briefing.gpx(a, TOUR)
    assert "Plan A" not in out and "Plan B" not in out and "Safe aspects" not in out and "suppressed" not in out
    assert "Route: Recon - Trailhead Meadow N slope at 39.80355" in out and "Recon pin: " in out
    high = assess(RECON_ZONE, props(4), TEL, STORM)
    assert high.plan == "NONE" and "- Recon pin (not recommended): " in briefing.summary(high, TOUR)
    assert "**Recon pin (<30°):** " in (md := briefing.markdown(high, TOUR, "", Settings())) and "NOT RECOMMENDED" in md
    missing = assess(RECON_ZONE, None, TEL, STORM)
    assert missing.plan == "NONE" and missing.flags[0] == NO_RATING_RECON
    assert missing.line_label == NO_TOUR_NO_RATING


@respx.mock
def test_custom_recon_zone_in_rank_and_plan(env: Path) -> None:
    mock_all()
    zones_file().write_text(zone_toml(RECON_ZONE), encoding="utf-8")
    r = runner.invoke(app, ["rank", "--date", "2026-12-05", "-r", "front-range"], env={"COLUMNS": "240"})
    assert r.exit_code == 0 and "Trailhead Meadow (custom)" in r.output
    r = runner.invoke(app, ["plan", "meadow", "--date", "2026-12-05"])
    assert r.exit_code == 0 and "Recon pin: " in r.output and "Plan A" not in r.output, r.output


def test_guide_caltopo() -> None:
    r = runner.invoke(app, ["guide", "caltopo"], env={"COLUMNS": "120"})
    assert r.exit_code == 0 and "MapBuilder Topo" in r.output and "46°–50°" in r.output
    assert runner.invoke(app, ["guide", "nope"]).exit_code == 2
