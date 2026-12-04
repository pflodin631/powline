"""Seed catalog of 18 Colorado backcountry zones plus 4 resort boundary gates (Front Range to the San Juans).

Coordinates and slope bands are approximate seeds for planning, not survey data (elev_m comes from USGS EPQS).
Only zones with verified=True have been checked on CalTopo; verify every line before committing to it.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

TREELINE_M = 3350  # ~11,000 ft; default (Front Range) treeline
M_TO_FT = 3.28084


Sport = Literal["snowboard", "splitboard", "ski"]
# terrain points lost per mile of flat exit
FLAT_EXIT_COST: dict[str, float] = {"snowboard": 2.0, "splitboard": 1.0, "ski": 0.5}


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
    summit_m: int
    aspects: tuple[str, ...]  # primary descent aspects
    plan_a: Spot  # >=30 deg line
    approach_mi: float
    flat_exit_mi: float  # flat exits cost a snowboard most, skis least (splitboards can tour out)
    fall_line: int  # 0-10: how direct the fall line is
    sheltered_b: bool  # Plan B is sheltered trees
    turnaround: str  # HH:MM local
    parking: str
    verified: bool = False  # pins checked on CalTopo / Garmin Explore
    treeline_m: int = TREELINE_M  # regional; Plan B must sit below it
    local_beta: str = ""  # one practical local note (verified zones only)
    plan_b: Spot | None = None  # <30 deg below-treeline gladed fallback; None for resort gates
    gate: bool = False  # resort boundary gate: excluded from rankings unless --gates
    resort_pass: str = ""  # Ikon / Epic / Independent (gates only)

    def terrain_score(self, sport: Sport = "snowboard") -> int:
        return max(0, self.fall_line - round(FLAT_EXIT_COST[sport] * self.flat_exit_mi))


ZONES: tuple[Zone, ...] = (
    Zone(
        slug="berthoud-pass",
        name="Berthoud Pass",
        region="front-range",
        summit_m=3700,
        aspects=("E", "NE", "N"),
        plan_a=Spot("Russell Peak / Mt Flora east bowls", 39.8035, -105.7925, 3614, (30, 38), ("E", "NE")),
        plan_b=Spot("Lower Current Creek glades", 39.8115, -105.7735, 3221, (22, 29), ("E", "NE", "N")),
        approach_mi=1.5,
        flat_exit_mi=0.0,
        fall_line=9,
        sheltered_b=True,
        turnaround="12:30",
        parking=(
            "Summit lot (~11,307 ft) fills by ~07:30 on powder Saturdays; "
            "no US-40 roadside parking (overflow at lower hairpin/Mary Jane)."
        ),
        local_beta=(
            "Both sides of US-40 drop into avalanche paths that end at the highway: start early and never descend "
            "onto the road with traffic below."
        ),
        verified=True,
    ),
    Zone(
        slug="loveland-pass",
        name="Loveland Pass",
        region="front-range",
        summit_m=3905,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Mount Sniktau / Cupid north bowls", 39.6714, -105.86427, 3905, (30, 40), ("N", "NE")),
        plan_b=Spot("Herman Gulch lower trees", 39.70394, -105.84715, 3164, (20, 28), ("N", "NE")),
        approach_mi=1.2,
        flat_exit_mi=0.3,
        fall_line=8,
        sheltered_b=False,
        turnaround="12:00",
        parking="Tiny lots fill by ~07:30; shuttle back up US-6 required.",
        local_beta=(
            "US-6 closes frequently in storms—check CDOT road status before driving up, and do not drop off the "
            "east side of the Sniktau ridge into Kearney Gulch."
        ),
        verified=True,
    ),
    Zone(
        slug="jones-pass",
        name="Jones Pass",
        region="front-range",
        summit_m=3750,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Jones Pass upper east bowl", 39.77364, -105.88439, 3652, (30, 38), ("NE", "E")),
        plan_b=Spot("West Fork Clear Creek lower trees", 39.76848, -105.81218, 3002, (18, 27), ("N", "NE")),
        approach_mi=2.8,
        flat_exit_mi=0.6,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking="Plowed trailhead holds ~15 cars; road can be rough. Arrive by 07:30.",
        local_beta=(
            "Approach follows Jones Pass Road (FR 144) beneath slide paths off Stanley and Red Mountains; watch "
            "for snowmobiles on the lower road and space out through runouts."
        ),
        verified=True,
    ),
    Zone(
        slug="brainard-lake",
        name="Brainard Lake",
        region="front-range",
        summit_m=3800,
        aspects=("N", "NE"),
        plan_a=Spot("Mitchell Lake to Pawnee east bowls", 40.0804, -105.60787, 3466, (30, 36), ("N", "NE")),
        plan_b=Spot("Little Raven / Brainard Lake glades", 40.07267, -105.56441, 3226, (15, 27), ("E", "SE")),
        approach_mi=3.0,
        flat_exit_mi=1.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="13:00",
        parking="Winter gate lot (Brainard Lake Rd, fee) fills by ~09:00 weekends.",
        local_beta=(
            "The winter gate adds ~2 mi each way on a busy multi-use trail; expect strong down-valley winds once "
            "you exit treeline toward Pawnee."
        ),
        verified=True,
    ),
    Zone(
        slug="hidden-valley",
        name="Hidden Valley (RMNP)",
        region="front-range",
        summit_m=3425,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Trail Ridge upper slopes", 40.38256, -105.69222, 3425, (30, 36), ("N", "NE", "E")),
        plan_b=Spot("Hidden Valley sheltered trees", 40.39373, -105.6612, 2947, (15, 26), ("N", "NE", "E")),
        approach_mi=1.8,
        flat_exit_mi=0.2,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        parking="RMNP winter pull-offs; park entrance fee applies. Lot fills by ~09:00.",
        local_beta=(
            "RMNP rules apply (no dogs); stay north/east of the Trail Ridge / Ute Trail crest so you do not drop "
            "into roadless Hayden Creek."
        ),
        verified=True,
    ),
    Zone(
        slug="cameron-pass",
        name="Cameron Pass",
        region="front-range",
        summit_m=3600,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Nokhu Crags / Montgomery east bowls", 40.48829, -105.89406, 3600, (30, 40), ("N", "NE")),
        plan_b=Spot(
            "Montgomery Pass / Lake Agnes lower glades", 40.54179, -105.88487, 3093, (18, 28), ("N", "NE", "E")
        ),
        approach_mi=2.2,
        flat_exit_mi=0.4,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        parking="Several plowed lots near the summit; usually space until ~09:30.",
        local_beta=(
            "West-side trailheads require a Colorado State Parks pass; watch overhead rock chutes and cliff bands"
            " below Nokhu Crags."
        ),
        verified=True,
    ),
    Zone(
        slug="butler-gulch",
        name="Butler Gulch (non-motorized)",
        region="front-range",
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Butler Gulch upper east bowl", 39.78342, -105.83994, 3678, (30, 38), ("E", "SE")),
        plan_b=Spot("Lower Butler Gulch trees", 39.7758, -105.86012, 3324, (18, 27), ("N", "NE")),
        approach_mi=2.5,
        flat_exit_mi=0.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking=(
            "Plowed trailhead holds ~10 cars; stay on the non-motorized (Butler Gulch) side of the "
            "Henderson Mine road. Arrive by 07:30."
        ),
        local_beta=(
            "Popular and busy: the upper trail crosses avalanche runouts below the bowl, so do not linger there "
            "and watch for parties above you."
        ),
        verified=True,
    ),
    Zone(
        slug="vail-pass",
        name="Vail Pass",
        region="vail-summit",
        summit_m=3600,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Shrine Mtn / Wilder Gulch", 39.5505, -106.219, 3266, (30, 38), ("N", "NE")),
        plan_b=Spot("Wilder Gulch lower trees", 39.543, -106.216, 3254, (18, 27), ("N", "NE")),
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
        summit_m=3900,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Fletcher / Pacific Peak bowls", 39.45, -106.195, 3883, (30, 38), ("N", "NE")),
        plan_b=Spot("Lower Gold Hill trees", 39.45552, -106.16231, 3477, (18, 27), ("N", "NE")),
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
        summit_m=3800,
        aspects=("E", "NE", "N"),
        plan_a=Spot("North Star Mountain east slopes", 39.3655, -106.076, 3599, (30, 36), ("E", "NE")),
        plan_b=Spot("Lower Blue River / Bemrose trees", 39.382, -106.058, 3302, (18, 27), ("E", "NE")),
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
        summit_m=3900,
        aspects=("E", "NE", "N"),
        plan_a=Spot("Independence Pass east bowls", 39.1, -106.599, 3459, (30, 38), ("E", "NE")),
        plan_b=Spot("Lake Creek lower trees", 39.1078, -106.6033, 3382, (18, 27), ("E", "NE")),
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
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Monument Ridge bowls", 38.506, -106.327, 3361, (30, 38), ("N", "NE")),
        plan_b=Spot("Old Monarch Pass Rd lower glades", 38.50549, -106.3538, 3349, (18, 27), ("N", "NE")),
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
        summit_m=3200,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Chair Mtn north slopes", 39.145, -107.275, 2998, (30, 36), ("N", "NE")),
        plan_b=Spot("McClure Pass lower aspens", 39.136, -107.284, 2817, (18, 27), ("N", "NE")),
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
        summit_m=3650,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Ruby Peak east bowls", 38.878, -107.1, 3165, (30, 38), ("N", "NE")),
        plan_b=Spot("Irwin lower trees", 38.88, -107.102, 3160, (18, 27), ("N", "NE")),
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
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Gothic / Baldy east bowls", 38.935, -107.018, 2980, (30, 38), ("N", "NE")),
        plan_b=Spot("Washington Gulch lower trees", 38.915, -107.005, 2948, (18, 27), ("N", "NE")),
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
        summit_m=3800,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Red Mtn #3 east bowls", 37.891, -107.705, 3531, (30, 40), ("N", "NE")),
        plan_b=Spot("Ironton Park lower trees", 37.904, -107.697, 3466, (18, 27), ("N", "NE")),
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
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Snowdon Peak east slopes", 37.725, -107.71, 3290, (30, 38), ("N", "NE")),
        plan_b=Spot("Andrews Lake trees", 37.7366, -107.6918, 3241, (18, 27), ("N", "NE")),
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
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Treasure Mtn bowls", 37.47, -106.82, 3277, (30, 38), ("N", "NE")),
        plan_b=Spot("Wolf Creek lower trees", 37.4806, -106.7804, 3216, (18, 27), ("N", "NE")),
        approach_mi=1.6,
        flat_exit_mi=0.4,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3500,
        parking="Lobo Overlook lot plowed; shared with Wolf Creek ski area traffic.",
    ),
    Zone(
        slug="loveland-gate",
        name="Loveland Ski Area (East Ridge Gate)",
        region="front-range",
        summit_m=3751,
        aspects=("E", "NE"),
        plan_a=Spot("East Ridge Gate", 39.65879, -105.88286, 3751, (30, 36), ("E", "NE")),
        approach_mi=0.3,
        flat_exit_mi=0.1,
        fall_line=8,
        sheltered_b=False,
        turnaround="14:00",
        parking="Loveland Basin/Valley lots; hitchhike or shuttle back up from US-6 switchbacks.",
        local_beta=(
            "Exit east off The Ridge boundary toward Pass Lake onto US-6 switchbacks; "
            "requires a shuttle car or hitchhike back up, and gates close mid-afternoon."
        ),
        verified=True,
        gate=True,
        resort_pass="Independent",
    ),
    Zone(
        slug="a-basin-gate",
        name="Arapahoe Basin (Zuma / Montezuma Gate)",
        region="front-range",
        summit_m=3247,
        aspects=("S", "SW"),
        plan_a=Spot("Zuma / Montezuma Gate", 39.60952, -105.90144, 3247, (30, 36), ("S", "SW")),
        approach_mi=0.2,
        flat_exit_mi=0.2,
        fall_line=8,
        sheltered_b=False,
        turnaround="14:00",
        parking="Early Riser / High Noon lots fill by ~08:00; stage a shuttle car on Montezuma Rd (CR 5).",
        local_beta=(
            "Drop west off the Montezuma Bowl boundary toward Montezuma Rd (CR 5); "
            "requires a shuttle car or ride back to A-Basin, and gates close mid-afternoon."
        ),
        verified=True,
        gate=True,
        resort_pass="Ikon",
    ),
    Zone(
        slug="winter-park-gate",
        name="Winter Park (First Creek Gate)",
        region="front-range",
        summit_m=3175,
        aspects=("E", "NE"),
        plan_a=Spot("First Creek Gate", 39.84618, -105.75954, 3175, (30, 35), ("E", "NE")),
        approach_mi=0.2,
        flat_exit_mi=0.1,
        fall_line=8,
        sheltered_b=False,
        turnaround="14:30",
        parking="Mary Jane base lots; hitchhike or shuttle back up US-40 from First Creek.",
        local_beta=(
            "Exit outside the Mary Jane / Panoramic Express boundary toward US-40; "
            "trend left (north) in the lower trees below 10,400 ft to hit the highway straightaway "
            "instead of the steep hairpin cut."
        ),
        verified=True,
        gate=True,
        resort_pass="Ikon",
    ),
    Zone(
        slug="vail-gate",
        name="Vail (Minturn Mile Gate)",
        region="vail-summit",
        summit_m=3234,
        aspects=("W", "NW", "SW"),
        plan_a=Spot("Minturn Mile Gate", 39.60079, -106.37188, 3234, (30, 35), ("W", "NW", "SW")),
        approach_mi=0.3,
        flat_exit_mi=1.2,
        fall_line=7,
        sheltered_b=False,
        turnaround="14:00",
        parking="Lionshead / Golden Peak parking; stage a shuttle car on Taylor St in Minturn.",
        local_beta=(
            "Exit south off Game Point / Grand Traverse into Game Creek; "
            "3-mile runout ends on Taylor St in Minturn (shuttle car required) and gates typically close by 14:30."
        ),
        verified=True,
        gate=True,
        resort_pass="Epic",
    ),
)

BY_SLUG: dict[str, Zone] = {z.slug: z for z in ZONES}
REGIONS = sorted({z.region for z in ZONES})


def haversine_mi(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a = math.sin(math.radians(lat2 - lat1) / 2) ** 2 + (
        math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 3958.8 * 2 * math.asin(math.sqrt(a))


def nearest_region(lat: float | None, lon: float | None) -> str | None:
    """Region of the tour zone closest to home (Plan A), or None when home is unset."""
    if lat is None or lon is None:
        return None
    tours = (z for z in ZONES if not z.gate)
    return min(tours, key=lambda z: haversine_mi(lat, lon, z.plan_a.lat, z.plan_a.lon)).region


def select_zones(
    lat: float | None,
    lon: float | None,
    radius_mi: float,
    region: str | None = None,
    everything: bool = False,
    zones: Iterable[Zone] = ZONES,
    gates: bool = False,
) -> tuple[Zone, ...]:
    """--all beats region beats radius from home (Plan A distance); no home means every zone.
    Resort gates only with gates=True."""
    zones = [z for z in zones if gates or not z.gate]
    if everything:
        return tuple(zones)
    if region:
        return tuple(z for z in zones if z.region == region)
    if lat is None or lon is None:
        return tuple(zones)
    return tuple(z for z in zones if haversine_mi(lat, lon, z.plan_a.lat, z.plan_a.lon) <= radius_mi)
