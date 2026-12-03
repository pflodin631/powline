"""Seed catalog of 18 Colorado backcountry zones (Front Range to the San Juans).

Coordinates and slope bands are approximate seeds for planning, not survey data (elev_m comes from USGS EPQS).
Only zones with verified=True have been checked on CalTopo; verify every line before committing to it.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass

TREELINE_M = 3350  # ~11,000 ft; default (Front Range) treeline
M_TO_FT = 3.28084


@dataclass(frozen=True)
class Spot:
    name: str
    lat: float
    lon: float
    elev_m: int
    slope_deg: tuple[int, int] = (0, 0)  # (min, max)
    aspects: tuple[str, ...] = ()


@dataclass(frozen=True)
class Zone:
    slug: str
    name: str
    region: str  # CAIC-style region slug, used by --region
    trailhead: Spot
    summit_m: int
    aspects: tuple[str, ...]  # primary riding aspects
    plan_a: Spot  # >=30 deg line
    plan_b: Spot  # <30 deg below-treeline gladed fallback
    decision: Spot  # go/no-go checkpoint
    approach_mi: float
    flat_exit_mi: float  # long flat exits are miserable on a snowboard
    fall_line: int  # 0-10: how direct the fall line is
    sheltered_b: bool  # Plan B is sheltered trees
    turnaround: str  # HH:MM local
    parking: str
    verified: bool = False  # pins checked on CalTopo / Garmin Explore
    treeline_m: int = TREELINE_M  # regional; Plan B must sit below it

    @property
    def board_score(self) -> int:
        return max(0, self.fall_line - round(2 * self.flat_exit_mi))


ZONES: tuple[Zone, ...] = (
    Zone(
        slug="berthoud-pass",
        name="Berthoud Pass",
        region="front-range",
        trailhead=Spot("Berthoud Pass summit lot", 39.7978, -105.7782, 3449),
        summit_m=3700,
        aspects=("E", "NE", "N"),
        plan_a=Spot("Russell Peak / Mt Flora east bowls", 39.8035, -105.7925, 3614, (30, 38), ("E", "NE")),
        plan_b=Spot("Lower Current Creek glades", 39.8115, -105.7735, 3221, (22, 29), ("E", "NE", "N")),
        decision=Spot("Treeline transition", 39.8000, -105.7840, 3556),
        approach_mi=1.5,
        flat_exit_mi=0.0,
        fall_line=9,
        sheltered_b=True,
        turnaround="12:30",
        parking=(
            "Summit lot (~11,307 ft) fills by ~07:30 on powder Saturdays; "
            "no US-40 roadside parking (overflow at lower hairpin/Mary Jane)."
        ),
        verified=True,
    ),
    Zone(
        slug="loveland-pass",
        name="Loveland Pass",
        region="front-range",
        trailhead=Spot("Loveland Pass summit lot", 39.6637, -105.8800, 3637),
        summit_m=3900,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Mount Sniktau / Cupid north bowls", 39.6615, -105.8695, 3619, (30, 40), ("N", "NE")),
        plan_b=Spot("Herman Gulch lower trees", 39.7045, -105.8900, 3337, (20, 28), ("N", "NE")),
        decision=Spot("East Loveland Pass ridge", 39.6650, -105.8755, 3715),
        approach_mi=1.2,
        flat_exit_mi=0.3,
        fall_line=8,
        sheltered_b=False,
        turnaround="12:00",
        parking="Tiny lots fill by ~07:30; shuttle back up US-6 required.",
        verified=True,
    ),
    Zone(
        slug="jones-pass",
        name="Jones Pass",
        region="front-range",
        trailhead=Spot("Henderson Mine / FR 144 lot", 39.7712, -105.8548, 3190),
        summit_m=3750,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Jones Pass upper east bowl", 39.7588, -105.8935, 3497, (30, 38), ("NE", "E")),
        plan_b=Spot("West Fork Clear Creek lower trees", 39.7702, -105.8565, 3190, (18, 27), ("N", "NE")),
        decision=Spot("Treeline at lower bowl", 39.7638, -105.8790, 3740),
        approach_mi=2.8,
        flat_exit_mi=0.6,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking="Plowed trailhead holds ~15 cars; road can be rough. Arrive by 07:30.",
        verified=True,
    ),
    Zone(
        slug="brainard-lake",
        name="Brainard Lake",
        region="front-range",
        trailhead=Spot("Brainard Lake winter gate", 40.0775, -105.5300, 3011),
        summit_m=3800,
        aspects=("E", "SE", "NE"),
        plan_a=Spot("Mitchell Lake to Pawnee east bowls", 40.0875, -105.6040, 3335, (30, 36), ("E", "NE")),
        plan_b=Spot("Brainard Rd / Sourdough Trail glades", 40.0770, -105.5420, 3154, (15, 27), ("E", "SE")),
        decision=Spot("Mitchell Lake junction", 40.0740, -105.5600, 3196),
        approach_mi=3.0,
        flat_exit_mi=1.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="13:00",
        parking="Winter gate lot (Brainard Lake Rd, fee) fills by ~09:00 weekends.",
        verified=True,
    ),
    Zone(
        slug="hidden-valley",
        name="Hidden Valley (RMNP)",
        region="front-range",
        trailhead=Spot("Hidden Valley, Trail Ridge Rd", 40.3950, -105.6600, 2972),
        summit_m=3320,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Trail Ridge upper slopes", 40.4025, -105.6645, 3271, (30, 36), ("N", "NE")),
        plan_b=Spot("Hidden Valley sheltered trees", 40.3965, -105.6640, 3098, (15, 26), ("N", "NE", "E")),
        decision=Spot("Upper tree edge", 40.3990, -105.6670, 3271),
        approach_mi=1.8,
        flat_exit_mi=0.2,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        parking="RMNP winter pull-offs; park entrance fee applies. Lot fills by ~09:00.",
        verified=True,
    ),
    Zone(
        slug="cameron-pass",
        name="Cameron Pass",
        region="front-range",
        trailhead=Spot("Cameron Pass summit lot", 40.5207, -105.8930, 3132),
        summit_m=3600,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Nokhu Crags / Montgomery east bowls", 40.4895, -105.9015, 3164, (30, 40), ("N", "NE")),
        plan_b=Spot("Montgomery Pass / Lake Agnes lower glades", 40.5010, -105.8890, 3043, (18, 28), ("N", "NE", "E")),
        decision=Spot("Nokhu/Montgomery treeline bench", 40.5045, -105.8945, 2991),
        approach_mi=2.2,
        flat_exit_mi=0.4,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        parking="Several plowed lots near the summit; usually space until ~09:30.",
        verified=True,
    ),
    Zone(
        slug="butler-gulch",
        name="Butler Gulch (non-motorized)",
        region="front-range",
        trailhead=Spot("Henderson Mine / FR 144 lot", 39.7712, -105.8548, 3190),
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Butler Gulch upper east bowl", 39.7795, -105.8850, 3675, (30, 38), ("E", "SE")),
        plan_b=Spot("Lower Butler Gulch trees", 39.774, -105.862, 3232, (18, 27), ("N", "NE")),
        decision=Spot("Butler Gulch treeline bench", 39.7765, -105.8750, 3408),
        approach_mi=2.5,
        flat_exit_mi=0.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking=(
            "Plowed trailhead holds ~10 cars; stay on the non-motorized (Butler Gulch) side of the "
            "Henderson Mine road. Arrive by 07:30."
        ),
        verified=True,
    ),
    Zone(
        slug="vail-pass",
        name="Vail Pass",
        region="vail-summit",
        trailhead=Spot("Vail Pass winter rec lot", 39.5322, -106.2162, 3229),
        summit_m=3600,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Shrine Mtn / Wilder Gulch", 39.5505, -106.219, 3266, (30, 38), ("N", "NE")),
        plan_b=Spot("Wilder Gulch lower trees", 39.543, -106.216, 3254, (18, 27), ("N", "NE")),
        decision=Spot("Wilder Gulch treeline", 39.546, -106.217, 3271),
        approach_mi=2.0,
        flat_exit_mi=0.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking="Vail Pass winter rec area lot (fee); fills by ~08:30 on weekends; mixed motorized/non-motorized use.",
    ),
    Zone(
        slug="mayflower-gulch",
        name="Mayflower Gulch",
        region="vail-summit",
        trailhead=Spot("Mayflower Gulch trailhead (CO-91)", 39.466, -106.175, 3640),
        summit_m=3900,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Fletcher / Pacific Peak bowls", 39.45, -106.195, 3883, (30, 38), ("N", "NE")),
        plan_b=Spot("Lower Gold Hill trees", 39.45552, -106.16231, 3477, (18, 27), ("N", "NE")),
        decision=Spot("Mayflower mill ruins", 39.454, -106.183, 3697),
        approach_mi=2.8,
        flat_exit_mi=1.0,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3480,
        parking="Small plowed lot on CO-91; fills by ~08:00 weekends. Road to the mine is often drifted.",
    ),
    Zone(
        slug="hoosier-pass",
        name="Hoosier Pass",
        region="vail-summit",
        trailhead=Spot("Hoosier Pass summit", 39.3618, -106.0625, 3516),
        summit_m=3800,
        aspects=("E", "NE", "N"),
        plan_a=Spot("North Star Mountain east slopes", 39.3655, -106.076, 3599, (30, 36), ("E", "NE")),
        plan_b=Spot("Lower Blue River / Bemrose trees", 39.382, -106.058, 3302, (18, 27), ("E", "NE")),
        decision=Spot("Hoosier Ridge treeline", 39.3635, -106.069, 3608),
        approach_mi=1.5,
        flat_exit_mi=0.4,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        parking="Summit pull-offs on CO-9; limited plowed space, arrive early.",
    ),
    Zone(
        slug="independence-pass-east",
        name="Twin Lakes / Independence Pass East",
        region="sawatch",
        trailhead=Spot("Independence Pass summit lot", 39.1087, -106.6128, 3307),
        summit_m=3900,
        aspects=("E", "NE", "N"),
        plan_a=Spot("Independence Pass east bowls", 39.1, -106.599, 3459, (30, 38), ("E", "NE")),
        plan_b=Spot("Lake Creek lower trees", 39.1078, -106.6033, 3382, (18, 27), ("E", "NE")),
        decision=Spot("Treeline below the pass", 39.103, -106.59, 3507),
        approach_mi=2.0,
        flat_exit_mi=0.8,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3400,
        parking="CO-82 closes for the winter at Twin Lakes; access is by ski/sled from the gate. Confirm status.",
    ),
    Zone(
        slug="monarch-pass",
        name="Monarch Pass",
        region="sawatch",
        trailhead=Spot("Monarch Pass summit", 38.4967, -106.3256, 3448),
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Monument Ridge bowls", 38.506, -106.327, 3361, (30, 38), ("N", "NE")),
        plan_b=Spot("Old Monarch Pass Rd lower glades", 38.50549, -106.3538, 3349, (18, 27), ("N", "NE")),
        decision=Spot("Treeline below the crest", 38.5015, -106.3265, 3351),
        approach_mi=1.8,
        flat_exit_mi=0.3,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3400,
        parking="Summit lots plowed; shared with Monarch Mountain ski traffic. Arrive by 08:00.",
    ),
    Zone(
        slug="mcclure-pass",
        name="McClure Pass",
        region="aspen",
        trailhead=Spot("McClure Pass summit pull-off (CO-133)", 39.1303, -107.2897, 2696),
        summit_m=3200,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Chair Mtn north slopes", 39.145, -107.275, 2998, (30, 36), ("N", "NE")),
        plan_b=Spot("McClure Pass lower aspens", 39.136, -107.284, 2817, (18, 27), ("N", "NE")),
        decision=Spot("Upper aspen edge", 39.14, -107.28, 2907),
        approach_mi=2.0,
        flat_exit_mi=0.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking="Roadside pull-offs on CO-133; limited plowed space.",
    ),
    Zone(
        slug="kebler-pass",
        name="Kebler Pass / Irwin",
        region="gunnison",
        trailhead=Spot("Irwin winter trailhead", 38.886, -107.09, 3381),
        summit_m=3650,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Ruby Peak east bowls", 38.878, -107.1, 3165, (30, 38), ("N", "NE")),
        plan_b=Spot("Irwin lower trees", 38.88, -107.102, 3160, (18, 27), ("N", "NE")),
        decision=Spot("Treeline above Irwin", 38.88, -107.097, 3215),
        approach_mi=2.5,
        flat_exit_mi=0.8,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3400,
        parking="Kebler Pass Rd is not plowed past the winter gate; approach is by ski/sled. Confirm access.",
    ),
    Zone(
        slug="washington-gulch",
        name="Washington Gulch (Crested Butte)",
        region="gunnison",
        trailhead=Spot("Washington Gulch Rd winter gate", 38.9, -106.997, 2843),
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Gothic / Baldy east bowls", 38.935, -107.018, 2980, (30, 38), ("N", "NE")),
        plan_b=Spot("Washington Gulch lower trees", 38.915, -107.005, 2948, (18, 27), ("N", "NE")),
        decision=Spot("Treeline in the gulch", 38.925, -107.012, 2953),
        approach_mi=3.5,
        flat_exit_mi=1.5,
        fall_line=5,
        sheltered_b=True,
        turnaround="13:00",
        treeline_m=3400,
        parking="Limited plowed parking at the gate; do not block the road. Arrive by 07:30.",
    ),
    Zone(
        slug="red-mountain-pass",
        name="Red Mountain Pass",
        region="san-juans",
        trailhead=Spot("Red Mountain Pass summit lot (US-550)", 37.8929, -107.7125, 3414),
        summit_m=3800,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Red Mtn #3 east bowls", 37.891, -107.705, 3531, (30, 40), ("N", "NE")),
        plan_b=Spot("Ironton Park lower trees", 37.904, -107.697, 3466, (18, 27), ("N", "NE")),
        decision=Spot("Treeline above Ironton Park", 37.898, -107.701, 3485),
        approach_mi=1.8,
        flat_exit_mi=0.4,
        fall_line=7,
        sheltered_b=False,
        turnaround="12:00",
        treeline_m=3500,
        parking="Plowed pull-offs along US-550; heavy avalanche-control closures, check CDOT before driving.",
    ),
    Zone(
        slug="molas-pass",
        name="Molas Pass",
        region="san-juans",
        trailhead=Spot("Molas Pass summit lot (US-550)", 37.7415, -107.69, 3204),
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Snowdon Peak east slopes", 37.725, -107.71, 3290, (30, 38), ("N", "NE")),
        plan_b=Spot("Andrews Lake trees", 37.7366, -107.6918, 3241, (18, 27), ("N", "NE")),
        decision=Spot("Treeline above Andrews Lake", 37.732, -107.7, 3318),
        approach_mi=1.8,
        flat_exit_mi=0.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3500,
        parking="Summit pull-offs on US-550; limited plowed space.",
    ),
    Zone(
        slug="wolf-creek-pass",
        name="Wolf Creek Pass (Lobo Overlook)",
        region="san-juans",
        trailhead=Spot("Lobo Overlook lot (US-160)", 37.4775, -106.8033, 3348),
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Treasure Mtn bowls", 37.47, -106.82, 3277, (30, 38), ("N", "NE")),
        plan_b=Spot("Wolf Creek lower trees", 37.4806, -106.7804, 3216, (18, 27), ("N", "NE")),
        decision=Spot("Treeline below the ridge", 37.474, -106.812, 3390),
        approach_mi=1.6,
        flat_exit_mi=0.4,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3500,
        parking="Lobo Overlook lot plowed; shared with Wolf Creek ski area traffic.",
    ),
)

BY_SLUG: dict[str, Zone] = {z.slug: z for z in ZONES}
REGIONS = sorted({z.region for z in ZONES})


def haversine_mi(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + (
        math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 3958.8 * 2 * math.asin(math.sqrt(a))


def select_zones(
    lat: float,
    lon: float,
    radius_mi: float,
    region: str | None = None,
    everything: bool = False,
    zones: Iterable[Zone] = ZONES,
) -> tuple[Zone, ...]:
    """--all beats region beats radius from home (trailhead distance)."""
    if everything:
        return tuple(zones)
    if region:
        return tuple(z for z in zones if z.region == region)
    return tuple(z for z in zones if haversine_mi(lat, lon, z.trailhead.lat, z.trailhead.lon) <= radius_mi)
