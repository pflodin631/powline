from dataclasses import replace

import pytest

from powline import briefing
from powline.analysis import Storm, Tel
from powline.models import CaicProps
from powline.scoring import NO_TOUR, NO_TOUR_FLAG, assess
from powline.zones import BY_SLUG

from .conftest import TOUR

STORM = Storm(6.0, 4.0, 8000, "falling", 15.0, 18.0, 270, 30.0, False)
TEL = Tel((1.0, 1.5, 2.0), (4.0, 8.0, 12.0), 16.7, TOUR)
# wind/corn tests pin Plan A to E/NE so catalog re-measurements don't move them
_B = BY_SLUG["berthoud-pass"]
ENE = replace(_B, plan_a=replace(_B.plan_a, aspects=("E", "NE")))


def props(level: int) -> CaicProps:
    return CaicProps(danger_level=level, travel_advice="x")


def test_moderate_keeps_plan_a() -> None:
    a = assess(BY_SLUG["berthoud-pass"], props(2), TEL, STORM)
    assert a.plan == "A" and a.band_m[1] == BY_SLUG["berthoud-pass"].plan_a.elev_m
    assert 0 <= a.score <= 100


def test_considerable_promotes_gladed_plan_b() -> None:
    z = BY_SLUG["hidden-valley"]
    a = assess(z, props(3), TEL, STORM)
    assert a.plan == "B" and a.band_m[1] <= 3350
    assert any("suppressed" in f for f in a.flags)
    assert a.score < assess(z, props(2), TEL, STORM).score


def test_missing_rating_fails_safe() -> None:
    a = assess(BY_SLUG["berthoud-pass"], None, TEL, STORM)
    assert a.plan == "B" and a.danger_label == "No CAIC rating"
    assert assess(BY_SLUG["berthoud-pass"], props(-1), TEL, STORM).plan == "B"


def test_slab_flag_and_leeward_exclusion() -> None:
    nw = Storm(6.0, 4.0, 8000, "falling", 15.0, 30.0, 300, 40.0, True)  # NW wind loads E but not NE
    a = assess(ENE, props(2), TEL, nw)
    assert any("wind-slab" in f for f in a.flags)
    assert a.plan == "A" and a.safe_aspects == ("NE",)


def test_slab_with_every_plan_a_aspect_loaded_falls_back() -> None:
    west = Storm(6.0, 4.0, 8000, "falling", 15.0, 30.0, 270, 40.0, True)  # loads E and NE
    a = assess(ENE, props(2), TEL, west)
    assert a.plan == "B" and any("Plan A suppressed" in f for f in a.flags)


def test_snow_and_cold_raise_score() -> None:
    z = BY_SLUG["loveland-pass"]
    dry = Storm(0.0, 0.0, 12000, "steady", 40.0, 0.0, 0, 0.0, False)
    assert assess(z, props(2), TEL, STORM).score > assess(z, props(2), None, dry).score


def test_band_is_never_inverted() -> None:
    # Plan B sits below Plan A and treeline
    a = assess(BY_SLUG["berthoud-pass"], props(3), TEL, STORM)
    assert a.band_m[0] <= a.band_m[1]


def test_all_aspects_loaded_below_slab_risk_is_flagged() -> None:
    mild = Storm(2.0, 0.0, 8000, "steady", 20.0, 16.0, 270, 20.0, False)
    a = assess(ENE, props(2), TEL, mild)
    assert a.plan == "A" and any("no unloaded option" in f for f in a.alerts)  # printed under the rank table
    assert briefing.aspects_text(a).startswith("none unloaded (E/NE); band")


@pytest.mark.parametrize("level", [4, 5])
def test_high_and_extreme_mean_no_tour(level: int) -> None:
    a = assess(BY_SLUG["hidden-valley"], props(level), TEL, STORM)
    assert a.plan == "NONE" and a.line_label == NO_TOUR and a.safe_aspects == ()
    assert NO_TOUR_FLAG in a.alerts and "- Plan B (not recommended):" in briefing.summary(a, TOUR)
    b = assess(BY_SLUG["hidden-valley"], props(3), TEL, STORM)
    assert b.plan == "B" and "- Plan B (recommended):" in briefing.summary(b, TOUR)


def test_band_and_sms_use_plan_coordinates() -> None:
    from powline.briefing import checkin_sms
    from powline.config import Settings

    z = BY_SLUG["loveland-pass"]
    assert z.plan_b is not None
    a, b = assess(z, props(2), TEL, STORM), assess(z, props(3), TEL, STORM)
    assert (a.plan, b.plan) == ("A", "B")
    assert a.band_m == (z.plan_b.elev_m, z.plan_a.elev_m)
    assert b.band_m == (z.plan_b.elev_m, z.treeline_m)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    for x, spot in ((a, z.plan_a), (b, z.plan_b)):
        assert f"{spot.lat:.5f}, {spot.lon:.5f}" in checkin_sms(x, TOUR, "", s)
    for v in (None, ""):
        assert "Vehicle" not in checkin_sms(a, TOUR, "", Settings(_env_file=None, vehicle_info=v))  # type: ignore[call-arg]


@pytest.mark.parametrize(("base", "penalty"), [(8.0, 10), (23.0, 1), (24.0, 0), (None, 0)])
def test_thin_base_penalty_boundary(base: float | None, penalty: int) -> None:
    z = BY_SLUG["berthoud-pass"]
    deep = Tel(TEL.swe, TEL.depth, TEL.density_pct, TOUR, 60.0)
    thin = Tel(TEL.swe, TEL.depth, TEL.density_pct, TOUR, base)
    a, b = assess(z, props(2), deep, STORM), assess(z, props(2), thin, STORM)
    assert round(a.score - b.score) == penalty
    assert b.base_depth_in == base


def test_tactical_notes_partial_full_and_warm() -> None:
    z = ENE
    partial = Storm(0.0, 0.0, 8000, "steady", 20.0, 18.0, 300, 20.0, False)  # NW loads E, not NE
    assert assess(z, props(2), TEL, partial).tactical_notes == (
        "NW wind loads E terrain — stick to unloaded NE aspects.",
    )
    full = Storm(0.0, 0.0, 8000, "steady", 20.0, 16.0, 270, 20.0, False)
    (note,) = assess(z, props(2), TEL, full).tactical_notes
    assert note.startswith("W wind loads all Plan A aspects (E/NE)")
    calm = Storm(0.0, 0.0, 8000, "steady", 20.0, 5.0, 270, 8.0, False)
    assert assess(z, props(2), TEL, calm).tactical_notes == ()
    assert assess(z, props(3), TEL, full).tactical_notes == ()  # Plan B: no Plan A wind note
    for warm in (replace(calm, freezing_level_ft=12000), replace(calm, max_temp_f=34.0)):
        assert assess(z, props(2), TEL, warm).tactical_notes == (
            "Freezing level rises above Plan A — tour early before solar aspects crust over.",
        )
    assert assess(z, props(2), TEL, replace(calm, freezing_level_ft=11000, max_temp_f=33.0)).tactical_notes == ()


def test_verified_zones_have_local_beta() -> None:
    from powline.zones import ZONES

    assert all(z.local_beta for z in ZONES if z.verified)


def test_ski_pays_less_for_long_flat_exits() -> None:
    z = BY_SLUG["brainard-lake"]  # fall_line 6, 1.5 mi flat exit
    assert [z.terrain_score(s) for s in ("snowboard", "splitboard", "ski")] == [3, 4, 5]
    board, ski = assess(z, props(2), TEL, STORM), assess(z, props(2), TEL, STORM, "ski")
    assert ski.score - board.score == 5.0
