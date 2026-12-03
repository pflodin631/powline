"""Seed catalog for the six Front Range zones.

Coordinates, elevations and slope bands are approximate seeds for planning, not survey data:
verify every line on CalTopo / Garmin Explore before committing to it.
"""

from dataclasses import dataclass

TREELINE_M = 3350  # ~11,000 ft; approximate Front Range treeline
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

    @property
    def board_score(self) -> int:
        return max(0, self.fall_line - round(2 * self.flat_exit_mi))


ZONES: tuple[Zone, ...] = (
    Zone(
        slug="berthoud-pass",
        name="Berthoud Pass",
        trailhead=Spot("Berthoud Pass summit lot", 39.7978, -105.7782, 3446),
        summit_m=3700,
        aspects=("E", "NE", "N"),
        plan_a=Spot("Mines Peak / Mt Flora east bowls", 39.8035, -105.7925, 3700, (30, 38), ("E", "NE")),
        plan_b=Spot("Lower Berthoud east-side trees", 39.7950, -105.7745, 3300, (22, 29), ("E", "NE", "N")),
        decision=Spot("Treeline transition", 39.8000, -105.7840, 3480),
        approach_mi=1.5,
        flat_exit_mi=0.0,
        fall_line=9,
        sheltered_b=True,
        turnaround="12:30",
        parking=(
            "Summit lot (~11,307 ft) fills by ~07:30 on powder Saturdays; "
            "no US-40 roadside parking (overflow at lower hairpin/Mary Jane)."
        ),
    ),
    Zone(
        slug="loveland-pass",
        name="Loveland Pass",
        trailhead=Spot("Loveland Pass summit lot", 39.6637, -105.8800, 3655),
        summit_m=3900,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Dry Gulch upper bowls", 39.6700, -105.8890, 3850, (30, 40), ("N", "NE")),
        plan_b=Spot("Dry Gulch lower trees", 39.6760, -105.8960, 3300, (20, 28), ("N", "NE")),
        decision=Spot("Ridge transition", 39.6670, -105.8845, 3720),
        approach_mi=1.2,
        flat_exit_mi=0.3,
        fall_line=8,
        sheltered_b=False,
        turnaround="12:00",
        parking="Tiny lots fill by ~07:30; shuttle back up US-6 required.",
    ),
    Zone(
        slug="jones-pass",
        name="Jones Pass",
        trailhead=Spot("Jones Pass trailhead (FSR 144)", 39.7600, -105.8870, 3350),
        summit_m=3750,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Jones Pass bowl", 39.7520, -105.8990, 3740, (30, 38), ("NE", "E")),
        plan_b=Spot("Butler Gulch / West Fork Clear Creek trees", 39.7570, -105.8890, 3250, (18, 27), ("N", "NE")),
        decision=Spot("Treeline at lower bowl", 39.7550, -105.8940, 3480),
        approach_mi=2.8,
        flat_exit_mi=0.6,
        fall_line=6,
        sheltered_b=True,
        turnaround="12:30",
        parking="Plowed trailhead holds ~15 cars; road can be rough. Arrive by 07:30.",
    ),
    Zone(
        slug="brainard-lake",
        name="Brainard Lake",
        trailhead=Spot("Brainard Lake winter gate", 40.0775, -105.5300, 3150),
        summit_m=3800,
        aspects=("E", "SE", "NE"),
        plan_a=Spot("Mitchell Lake to Pawnee east bowls", 40.0700, -105.5750, 3700, (30, 36), ("E", "NE")),
        plan_b=Spot("Brainard Rd / Sourdough Trail glades", 40.0770, -105.5420, 3250, (15, 27), ("E", "SE")),
        decision=Spot("Mitchell Lake junction", 40.0740, -105.5600, 3350),
        approach_mi=3.0,
        flat_exit_mi=1.5,
        fall_line=6,
        sheltered_b=True,
        turnaround="13:00",
        parking="Winter gate lot (Brainard Lake Rd, fee) fills by ~09:00 weekends.",
    ),
    Zone(
        slug="hidden-valley",
        name="Hidden Valley (RMNP)",
        trailhead=Spot("Hidden Valley, Trail Ridge Rd", 40.3950, -105.6600, 2900),
        summit_m=3300,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Trail Ridge upper slopes", 40.4020, -105.6700, 3300, (30, 36), ("N", "NE")),
        plan_b=Spot("Hidden Valley sheltered trees", 40.3965, -105.6640, 2950, (15, 26), ("N", "NE", "E")),
        decision=Spot("Upper tree edge", 40.3990, -105.6670, 3050),
        approach_mi=1.8,
        flat_exit_mi=0.2,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        parking="RMNP winter pull-offs; park entrance fee applies. Lot fills by ~09:00.",
    ),
    Zone(
        slug="cameron-pass",
        name="Cameron Pass",
        trailhead=Spot("Cameron Pass summit lot", 40.5207, -105.8930, 3130),
        summit_m=3600,
        aspects=("N", "NE", "E"),
        plan_a=Spot("Nokhu Crags / Montgomery east bowls", 40.4890, -105.9100, 3500, (30, 40), ("N", "NE")),
        plan_b=Spot("Montgomery Pass / Lake Agnes lower glades", 40.5010, -105.8890, 3150, (18, 28), ("N", "NE", "E")),
        decision=Spot("Treeline below Nokhu", 40.5000, -105.9000, 3300),
        approach_mi=2.2,
        flat_exit_mi=0.4,
        fall_line=7,
        sheltered_b=True,
        turnaround="12:30",
        parking="Several plowed lots near the summit; usually space until ~09:30.",
    ),
)

BY_SLUG: dict[str, Zone] = {z.slug: z for z in ZONES}
