"""Catalog of 18 Colorado backcountry zones plus 4 resort boundary gates (Front Range to the San Juans).

Every pin is audited on CalTopo (verified=True) and elev_m comes from USGS EPQS; slope bands remain approximate.
Plan B sits below the zone's treeline and Plan A; Molas Pass is steep-only (no Plan B, NO TOUR when Plan A closes).
"""

import json
import math
import os
import tomllib
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter, ValidationError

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
    slope_deg: tuple[int, int]  # (min, max); min == max for one measured value (`add`)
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
    exit_elev_m: int | None = None  # bottom of the descent when there is no Plan B (road / trailhead)
    gate: bool = False  # resort boundary gate: excluded from rankings unless --gates
    resort_pass: str = ""  # Ikon / Epic / Independent (gates only)
    recon: bool = False  # conditions-only spot: plan_a is one <30° pin, never a Plan A/B recommendation
    custom: bool = False  # loaded from the user's zones.toml, not this catalog

    def terrain_score(self, sport: Sport = "snowboard") -> int:
        return max(0, self.fall_line - round(FLAT_EXIT_COST[sport] * self.flat_exit_mi))


ZONES: tuple[Zone, ...] = (
    Zone(
        slug="berthoud-pass",
        name="Berthoud Pass",
        region="front-range",
        summit_m=3700,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Russell Peak / Mt Flora north bowls", 39.80355, -105.79124, 3609, (30, 38), ("N",)),
        plan_b=Spot("Lower Current Creek glades", 39.81172, -105.77889, 3354, (22, 29), ("E", "NE", "N")),
        approach_mi=1.5,
        flat_exit_mi=0.0,
        fall_line=9,
        sheltered_b=True,
        treeline_m=3400,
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
        aspects=("W", "NW"),
        plan_a=Spot("Mt Sniktau / Cupid W/NW bowls", 39.6714, -105.86427, 3905, (30, 40), ("W", "NW")),
        plan_b=Spot("Dry Gulch lower trees", 39.68496, -105.8792, 3297, (20, 28), ("W", "NW")),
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
        plan_b=Spot("West Fork Clear Creek lower trees", 39.76971, -105.82705, 3156, (18, 27), ("N", "NE")),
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
        aspects=("E", "SE"),
        plan_a=Spot("Mitchell Lake to Pawnee SE bowls", 40.07923, -105.59809, 3459, (30, 36), ("SE",)),
        plan_b=Spot("Little Raven / Brainard Lake glades", 40.06919, -105.5481, 3261, (15, 27), ("E", "SE")),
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
        plan_a=Spot("Trail Ridge upper slopes", 40.39569, -105.69229, 3394, (30, 36), ("NE",)),
        plan_b=Spot("Hidden Valley sheltered trees", 40.39455, -105.65231, 2862, (15, 26), ("N", "NE", "E")),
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
        plan_a=Spot("South Diamond / Montgomery NE bowls", 40.51469, -105.90305, 3513, (30, 40), ("N", "NE")),
        plan_b=Spot(
            "Montgomery Pass / Lake Agnes lower glades", 40.54564, -105.86671, 3175, (18, 28), ("N", "NE", "E")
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
        summit_m=3746,
        aspects=("N", "NE"),
        plan_a=Spot("Upper Butler Gulch / Vasquez Ridge NE bowls", 39.758, -105.87455, 3746, (30, 38), ("NE",)),
        plan_b=Spot("Lower Butler Gulch trees", 39.76662, -105.8549, 3256, (18, 27), ("N", "NE")),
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
        summit_m=3626,
        aspects=("NE", "SW"),
        plan_a=Spot("Shrine Mtn / Wilder Gulch", 39.55589, -106.20214, 3626, (30, 38), ("SW",)),
        plan_b=Spot("Vail Pass / Corral Creek NE glades", 39.52588, -106.22471, 3269, (18, 27), ("NE",)),
        approach_mi=2.0,
        flat_exit_mi=0.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking="Vail Pass winter rec area lot (fee); fills by ~08:30 on weekends; mixed motorized/non-motorized use.",
        local_beta=(
            "North of I-70 (Shrine Bowl) is non-motorized while south of the highway sees heavy snowmobile "
            "traffic; a Vail Pass Winter Recreation Area fee is required."
        ),
        verified=True,
    ),
    Zone(
        slug="mayflower-gulch",
        name="Mayflower Gulch",
        region="vail-summit",
        summit_m=3900,
        aspects=("N", "NE", "NW"),
        plan_a=Spot("Upper Mayflower / Atlantic Peak NW bowls", 39.40541, -106.13559, 3823, (30, 38), ("N", "NW")),
        plan_b=Spot("Mayflower Gulch / Boston Mine glades", 39.41976, -106.15865, 3536, (18, 27), ("N", "NE")),
        approach_mi=2.8,
        flat_exit_mi=1.0,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3550,
        parking="Small plowed lot on CO-91; fills by ~08:00 weekends. Road to the mine is often drifted.",
        local_beta=(
            "Approach follows a popular, often wind-drifted mining road beneath large slide paths off Fletcher "
            "and Atlantic Peaks; space out through runouts."
        ),
        verified=True,
    ),
    Zone(
        slug="hoosier-pass",
        name="Hoosier Pass",
        region="vail-summit",
        summit_m=3800,
        aspects=("N", "NE", "E"),
        plan_a=Spot("North Star Mtn N/NE slopes", 39.37223, -106.07659, 3623, (30, 36), ("N", "NE")),
        plan_b=Spot("Lower Blue River / Bemrose trees", 39.37195, -106.04897, 3432, (18, 27), ("E", "NE")),
        approach_mi=1.5,
        flat_exit_mi=0.4,
        fall_line=7,
        sheltered_b=True,
        treeline_m=3500,
        turnaround="12:30",
        parking="Summit pull-offs on CO-9; limited plowed space, arrive early.",
        local_beta=(
            "Plowed summit pull-offs on CO-9 are small and fill early; upper North Star slopes are heavily wind-"
            "affected above treeline—watch for cross-loaded gullies."
        ),
        verified=True,
    ),
    Zone(
        slug="independence-pass-east",
        name="Twin Lakes / Independence Pass East",
        region="sawatch",
        summit_m=3900,
        aspects=("N", "NW"),
        plan_a=Spot("Lake Creek / Sayres NW bowls", 39.09008, -106.56233, 3689, (30, 38), ("NW",)),
        plan_b=Spot("Twin Lakes south glades", 39.05813, -106.4992, 3207, (18, 27), ("N", "NW")),
        approach_mi=2.0,
        flat_exit_mi=0.8,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3400,
        parking="CO-82 closes for the winter at Twin Lakes; access is by ski/sled from the gate. Confirm status.",
        local_beta=(
            "CO-82 is closed and unplowed past the Twin Lakes winter gate—expect a long road approach beneath "
            "massive slide paths running to the highway."
        ),
        verified=True,
    ),
    Zone(
        slug="monarch-pass",
        name="Monarch Pass",
        region="sawatch",
        summit_m=3700,
        aspects=("N", "NE"),
        plan_a=Spot("Monument Ridge bowls", 38.49643, -106.3175, 3565, (30, 38), ("NE",)),
        plan_b=Spot("Old Monarch Pass Rd lower glades", 38.50549, -106.3538, 3349, (18, 27), ("N", "NE")),
        approach_mi=1.8,
        flat_exit_mi=0.3,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3400,
        parking="Summit lots plowed; shared with Monarch Mountain ski traffic. Arrive by 08:00.",
        local_beta=(
            "Summit parking is shared with Monarch Mountain ski traffic; if accessing via resort boundary gates, "
            "verify gate status and avoid dropping into wrong-drainage exits."
        ),
        verified=True,
    ),
    Zone(
        slug="mcclure-pass",
        name="McClure Pass",
        region="aspen",
        summit_m=3200,
        aspects=("N", "NE"),
        plan_a=Spot("Chair Mtn north slopes", 39.14454, -107.27612, 3022, (30, 36), ("N", "NE")),
        plan_b=Spot("McClure Pass lower aspens", 39.14156, -107.29298, 2897, (18, 27), ("N", "NE")),
        approach_mi=2.0,
        flat_exit_mi=0.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking="Roadside pull-offs on CO-133; limited plowed space.",
        local_beta=(
            "Limited plowed parking on CO-133; steep north-facing terrain below Chair Mountain holds persistent "
            "slabs and cliff bands—probe carefully before committing."
        ),
        verified=True,
    ),
    Zone(
        slug="kebler-pass",
        name="Kebler Pass / Irwin",
        region="gunnison",
        summit_m=3770,
        aspects=("N", "NE"),
        plan_a=Spot("Scarp Ridge / Ruby Peak NE bowls", 38.89815, -107.12667, 3770, (30, 38), ("NE",)),
        plan_b=Spot("Irwin lower trees", 38.88224, -107.09845, 3212, (18, 27), ("N", "NE")),
        approach_mi=2.5,
        flat_exit_mi=0.8,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3400,
        parking="Kebler Pass Rd is not plowed past the winter gate; approach is by ski/sled. Confirm access.",
        local_beta=(
            "Kebler Pass Rd is unplowed past the winter gate and sees heavy snowmobile and Irwin snowcat "
            "traffic—stay alert on the road approach."
        ),
        verified=True,
    ),
    Zone(
        slug="washington-gulch",
        name="Washington Gulch (Crested Butte)",
        region="gunnison",
        summit_m=3700,
        aspects=("N", "NE", "SW", "W"),
        plan_a=Spot("Baldy / Cinnamon Mtn SW bowls", 38.93427, -107.03698, 3187, (30, 38), ("SW", "W")),
        plan_b=Spot("Washington Gulch lower trees", 38.91833, -106.98965, 3007, (18, 27), ("N", "NE")),
        approach_mi=3.5,
        flat_exit_mi=1.5,
        fall_line=5,
        sheltered_b=True,
        turnaround="13:00",
        treeline_m=3400,
        parking="Limited plowed parking at the gate; do not block the road. Arrive by 07:30.",
        local_beta=(
            "Tight plowed parking at the winter gate (never block the turnaround); expect a long, flat road exit "
            "and overhead slide paths off Gothic and Baldy."
        ),
        verified=True,
    ),
    Zone(
        slug="red-mountain-pass",
        name="Red Mountain Pass",
        region="san-juans",
        summit_m=3800,
        aspects=("N", "NE", "W", "NW"),
        plan_a=Spot("Red Mtn #3 W/NW bowls", 37.89942, -107.69846, 3553, (30, 40), ("W", "NW")),
        plan_b=Spot("Ironton Park lower trees", 37.89975, -107.70704, 3417, (18, 27), ("N", "NE")),
        approach_mi=1.8,
        flat_exit_mi=0.4,
        fall_line=7,
        sheltered_b=False,
        turnaround="12:00",
        treeline_m=3500,
        parking="Plowed pull-offs along US-550; heavy avalanche-control closures, check CDOT before driving.",
        local_beta=(
            "US-550 crosses major highway-reaching slide paths with frequent CDOT mitigation closures—check road "
            "status and avoid lingering in valley runouts."
        ),
        verified=True,
    ),
    Zone(
        slug="molas-pass",
        name="Molas Pass",
        region="san-juans",
        summit_m=3700,
        aspects=("W", "NW"),
        plan_a=Spot("Grand Turk W/NW bowls", 37.71593, -107.6897, 3682, (30, 38), ("W", "NW")),
        approach_mi=1.8,
        flat_exit_mi=0.5,
        fall_line=6,
        sheltered_b=False,
        turnaround="12:30",
        treeline_m=3500,
        parking="Summit pull-offs on US-550; limited plowed space.",
        local_beta=(
            "High-alpine San Juan terrain off US-550 with wind-loaded bowls and cliff bands; check CDOT highway "
            "conditions and treat as a steep-only objective."
        ),
        exit_elev_m=3261,
        verified=True,
    ),
    Zone(
        slug="wolf-creek-pass",
        name="Wolf Creek Pass (Lobo Overlook)",
        region="san-juans",
        summit_m=3700,
        aspects=("N", "NE"),
        plan_a=Spot("Treasure Mtn bowls", 37.46617, -106.82149, 3381, (30, 38), ("N",)),
        plan_b=Spot("Pass Creek / Wolf Creek NE glades", 37.49728, -106.76466, 2908, (18, 27), ("NE",)),
        approach_mi=1.6,
        flat_exit_mi=0.4,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        treeline_m=3500,
        parking="Lobo Overlook lot plowed; shared with Wolf Creek ski area traffic.",
        local_beta=(
            "Lobo Overlook shares access with Wolf Creek Ski Area and snowmobile traffic; deep snowpack hides "
            "tree wells and cliff drops off Treasure Mountain."
        ),
        verified=True,
    ),
    Zone(
        slug="loveland-gate",
        name="Loveland Ski Area (East Ridge Gate)",
        region="front-range",
        summit_m=3751,
        aspects=("NE", "E"),
        plan_a=Spot("East Ridge Gate", 39.66406, -105.87614, 3673, (30, 36), ("E", "NE")),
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
        exit_elev_m=3505,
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
        exit_elev_m=2960,
        verified=True,
        gate=True,
        resort_pass="Ikon",
    ),
    Zone(
        slug="winter-park-gate",
        name="Winter Park (First Creek Gate)",
        region="front-range",
        summit_m=3357,
        aspects=("NE", "E"),
        plan_a=Spot("First Creek Gate", 39.8477, -105.76836, 3357, (30, 35), ("E", "NE")),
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
        exit_elev_m=2960,
        verified=True,
        gate=True,
        resort_pass="Ikon",
    ),
    Zone(
        slug="vail-gate",
        name="Vail (Minturn Mile Gate)",
        region="vail-summit",
        summit_m=3234,
        aspects=("SW", "W", "NW"),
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
        exit_elev_m=2396,
        verified=True,
        gate=True,
        resort_pass="Epic",
    ),
)

BY_SLUG: dict[str, Zone] = {z.slug: z for z in ZONES}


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


DEFAULT_ZONES_FILE = "~/.config/powline/zones.toml"
_ZONE = TypeAdapter(Zone)


def zones_file() -> Path:
    """User spots file; POWLINE_ZONES_FILE overrides the default (read from the environment, not .env)."""
    return Path(os.environ.get("POWLINE_ZONES_FILE") or DEFAULT_ZONES_FILE).expanduser()


def load_custom(path: Path) -> tuple[Zone, ...]:
    """[[zone]] tables from a zones.toml; empty when the file is missing. ValueError names the file on bad input."""
    if not path.exists():
        return ()
    try:
        tables = tomllib.loads(path.read_text(encoding="utf-8-sig")).get("zone", [])
        return tuple(replace(_ZONE.validate_python(t), custom=True) for t in tables)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, ValidationError) as e:
        raise ValueError(f"{path}: {e}") from None


def all_zones() -> tuple[Zone, ...]:
    """Built-in catalog plus the user's custom spots; a custom slug may not repeat any other."""
    custom = load_custom(zones_file())
    slugs = [z.slug for z in (*ZONES, *custom)]
    if dup := sorted({s for s in slugs if slugs.count(s) > 1}):
        raise ValueError(f"{zones_file()}: slug already used: {', '.join(dup)}")
    return (*ZONES, *custom)


def _toml(v: object) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int | float):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)  # a JSON string is a valid TOML basic string
    if isinstance(v, list | tuple):
        return "[" + ", ".join(map(_toml, v)) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_toml(x)}" for k, x in v.items()) + " }"
    raise TypeError(f"no TOML form for {v!r}")


def zone_toml(z: Zone) -> str:
    """One [[zone]] table that load_custom reads back to the same Zone."""
    fields = {k: v for k, v in asdict(z).items() if v is not None and k != "custom"}
    return "[[zone]]\n" + "".join(f"{k} = {_toml(v)}\n" for k, v in fields.items())
