from datetime import timedelta
from pathlib import Path

import pytest
import respx
from typer.testing import CliRunner

import powline.cli as cli
from powline.cli import app
from powline.db import DB
from powline.scoring import STALE_FORECAST
from powline.service import assess_all
from powline.zones import BY_SLUG, ZONES, Zone, nearest_region, select_zones

from .conftest import NOW, TOUR
from .test_cli import fixed_clock, mock_all  # noqa: F401

runner = CliRunner()
HOME = (39.74, -104.99)  # Denver
PARTIAL = {z.slug for z in select_zones(*HOME, 110.0)}


GATES = {"loveland-gate", "a-basin-gate", "winter-park-gate", "vail-gate"}


def test_catalog_is_unique_and_every_zone_is_verified() -> None:
    assert len(ZONES) == 22 and len(BY_SLUG) == 22 and all(z.verified for z in ZONES)
    assert {z.slug for z in ZONES if z.gate} == GATES
    assert all(z.plan_b is None and z.resort_pass for z in ZONES if z.gate)
    assert {z.slug for z in ZONES if not z.gate and z.plan_b is None} == {"molas-pass"}  # steep-only pass
    assert {z.region for z in ZONES} == {"front-range", "vail-summit", "sawatch", "aspen", "gunnison", "san-juans"}
    assert BY_SLUG["berthoud-pass"].plan_a.name == "Russell Peak / Mt Flora north bowls"
    assert not {"trailhead", "decision"} & set(Zone.__dataclass_fields__)


def test_home_radius_region_and_all() -> None:
    near = {z.slug for z in select_zones(*HOME, 110.0)}
    assert {"berthoud-pass", "butler-gulch", "vail-pass"} <= near and "wolf-creek-pass" not in near
    assert {z.slug for z in select_zones(*HOME, 110.0, region="san-juans")} == {
        "red-mountain-pass", "molas-pass", "wolf-creek-pass"
    }  # fmt: skip
    assert len(select_zones(*HOME, 1.0, everything=True)) == 18
    assert len(select_zones(*HOME, 1.0, everything=True, gates=True)) == 22
    assert select_zones(*HOME, 1.0) == ()
    assert len(select_zones(None, None, 1.0)) == 18  # no home: every tour zone
    assert {z.region for z in select_zones(None, None, 1.0, region="sawatch")} == {"sawatch"}  # region without home
    assert nearest_region(*HOME) == "front-range" and nearest_region(37.27, -107.88) == "san-juans"
    assert nearest_region(None, None) is None


def test_gates_are_excluded_unless_asked() -> None:
    assert not GATES & {z.slug for z in select_zones(*HOME, 110.0)}
    assert not GATES & {z.slug for z in select_zones(*HOME, 110.0, region="front-range")}
    assert {"loveland-gate", "winter-park-gate", "a-basin-gate"} <= {
        z.slug for z in select_zones(*HOME, 110.0, region="front-range", gates=True)
    }


@respx.mock
def test_cli_filters_sync_and_rank(env: Path, fixed_clock: None) -> None:  # noqa: F811
    mock_all()
    r = runner.invoke(app, ["sync"])
    assert f"Open-Meteo: {len(select_zones(*HOME, 110.0))} zones" in r.output
    assert runner.invoke(app, ["sync", "--all"]).exit_code == 0
    out = runner.invoke(app, ["rank", "--region", "sawatch"], env={"COLUMNS": "240"}).output
    assert "Monarch" in out and "Berthoud" not in out and "(unverified)" not in out
    assert runner.invoke(app, ["rank", "--region", "nope"]).exit_code != 0


@respx.mock
def test_plan_has_no_unverified_warning(env: Path, fixed_clock: None) -> None:  # noqa: F811
    mock_all()
    runner.invoke(app, ["sync", "--all"])
    args = ["--date", "2026-12-05", "--partner", "Alex"]
    assert "Unverified zone" not in runner.invoke(app, ["plan", "monarch-pass", *args]).output
    assert "Unverified zone" not in (env / "out" / "2026-12-05-monarch-pass.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("z", ZONES, ids=lambda z: z.slug)
def test_plan_b_is_below_treeline_and_below_plan_a(z: Zone) -> None:
    if z.plan_b is not None:
        assert z.plan_b.elev_m < z.treeline_m and z.plan_b.elev_m < z.plan_a.elev_m
    assert z.plan_a.elev_m <= z.summit_m


@pytest.mark.parametrize("z", ZONES, ids=lambda z: z.slug)
def test_zone_aspects_cover_plan_a_and_plan_b(z: Zone) -> None:
    assert set(z.plan_a.aspects) <= set(z.aspects)
    if z.plan_b is not None:
        assert set(z.plan_b.aspects) <= set(z.aspects)


@respx.mock
def test_partial_sync_flags_skipped_zone_stale(env: Path, fixed_clock: None, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    mock_all()
    runner.invoke(app, ["sync", "--all"])
    later = NOW + timedelta(hours=24)
    monkeypatch.setattr(cli, "now_local", lambda: later)
    assert runner.invoke(app, ["sync"]).exit_code == 0
    assert "wolf-creek-pass" not in PARTIAL
    flags = {a.zone.slug: a.flags for a in assess_all(DB(str(env / "data" / "p.duckdb")), TOUR, later)}
    assert STALE_FORECAST in flags["wolf-creek-pass"]
    assert all(STALE_FORECAST not in flags[s] for s in PARTIAL)
