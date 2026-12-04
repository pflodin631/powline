"""Deterministic 0-100 zone score with hard avalanche-safety overrides."""

from dataclasses import dataclass, field

from .analysis import SLAB_WIND_MPH, Storm, Tel, compass, wind_aspects
from .models import CaicProps
from .zones import Zone

DANGER_NAMES = {1: "Low", 2: "Moderate", 3: "Considerable", 4: "High", 5: "Extreme"}
UNKNOWN_DANGER = "No CAIC rating"
EXPIRED = "CAIC rating expired"
STALE_FORECAST = "Forecast >12h old — run sync"
STALE_SNOTEL = "SNOTEL telemetry stale (>48h)"
NO_TOUR = "NO TOUR — High/Extreme danger (avoid avalanche terrain)"
NO_TOUR_FLAG = "High/Extreme: avoid avalanche terrain, consider not going"
NO_UNLOADED = "Every Plan A aspect is wind-loaded: no unloaded option, assess slabs carefully"
ALERTS = {EXPIRED, STALE_FORECAST, STALE_SNOTEL, NO_TOUR_FLAG, NO_UNLOADED}  # flags that must be shown prominently


THIN_BASE_IN = 24.0


def thin_base_penalty(base_in: float | None) -> int:
    """Early-season sharky-coverage penalty: 0 at/above 24", up to 10."""
    return 0 if base_in is None or base_in >= THIN_BASE_IN else min(10, round((THIN_BASE_IN - base_in) * 0.6))


@dataclass(frozen=True)
class Assessment:
    zone: Zone
    caic: CaicProps | None
    tel: Tel | None
    storm: Storm
    score: float
    plan: str  # "A", "B" or "NONE" (no tour)
    safe_aspects: tuple[str, ...]
    band_m: tuple[int, int]
    flags: list[str] = field(default_factory=list)

    @property
    def base_depth_in(self) -> float | None:
        return self.tel.base_depth_in if self.tel else None

    @property
    def forecast_snow_in(self) -> float | None:
        return self.storm.forecast_snow_in

    @property
    def day_peak_mph(self) -> float | None:
        return self.storm.day_peak_mph

    @property
    def max_temp_f(self) -> float | None:
        return self.storm.max_temp_f

    @property
    def freezing_level_ft(self) -> float | None:
        return self.storm.freezing_level_ft

    @property
    def danger_label(self) -> str:
        lvl = self.caic.danger_level if self.caic else 0
        return f"{lvl} {DANGER_NAMES[lvl]}" if lvl in DANGER_NAMES else UNKNOWN_DANGER

    @property
    def line_label(self) -> str:
        return {"A": "Plan A (steep)", "B": "Plan B (<30° trees)"}.get(self.plan, NO_TOUR)

    @property
    def alerts(self) -> list[str]:
        return [f for f in self.flags if f in ALERTS]


def assess(zone: Zone, caic: CaicProps | None, tel: Tel | None, storm: Storm) -> Assessment:
    lvl = caic.danger_level if caic else -1
    lee, _ = wind_aspects(storm.wind_mph, storm.wind_from_deg)
    # Fail safe: no usable rating is treated like Considerable.
    suppress_a = lvl < 1 or lvl >= 3
    all_loaded = bool(lee) and set(zone.plan_a.aspects) <= lee
    flags: list[str] = []
    if lvl not in DANGER_NAMES:
        flags.append("No current CAIC rating: treating as Considerable, Plan A suppressed")
    elif suppress_a:
        flags.append(f"CAIC {DANGER_NAMES[lvl]}: steep/above-treeline Plan A suppressed")
    if storm.slab_risk:
        flags.append(f"High wind-slab risk: ridge wind >{SLAB_WIND_MPH:.0f} mph during/after snowfall")

    if storm.slab_risk and all_loaded and not suppress_a:
        suppress_a = True
        flags.append("Every Plan A aspect is wind-loaded under active slab risk: Plan A suppressed")
    swe72 = tel.swe[2] if tel and tel.swe[2] is not None else None
    depth72 = tel.depth[2] if tel and tel.depth[2] is not None else None
    new_in = max(depth72 or 0.0, storm.trailing72_in) + storm.forward48_in
    swe_in = swe72 if swe72 is not None else 0.1 * new_in

    pts = 35 * min(1.0, new_in / 12)
    pts += 10 * min(1.0, max(swe_in, 0.0) / 1.2)
    if lee:
        pts += 15 * sum(a in lee for a in zone.aspects) / len(zone.aspects)
    if storm.temp_f is not None:
        pts += 15 * min(1.0, max(0.0, (32 - storm.temp_f) / 17))
    pts += 2.5 * zone.board_score
    base = tel.base_depth_in if tel else None
    if penalty := thin_base_penalty(base):
        pts -= penalty
        flags.append(f'Thin base ({base:.0f}"): early-season coverage penalty -{penalty}')
    if suppress_a:  # danger penalty, halved when Plan B is sheltered trees
        pts -= 8 * ((lvl if lvl > 2 else 3) - 2) * (0.5 if zone.sheltered_b else 1.0)

    if lvl >= 4:
        plan, aspects, band = "NONE", tuple[str, ...](), (zone.plan_a.elev_m, zone.plan_a.elev_m)
        flags.append(NO_TOUR_FLAG)
    elif suppress_a:
        plan, spot = "B", zone.plan_b
        aspects = spot.aspects
        band = (min(spot.elev_m, zone.treeline_m), max(spot.elev_m, zone.treeline_m))
    else:
        plan, spot = "A", zone.plan_a
        aspects = tuple(a for a in spot.aspects if a not in lee)
        band = (min(zone.plan_b.elev_m, spot.elev_m), max(zone.plan_b.elev_m, spot.elev_m))
        if not aspects:  # loading is below slab-risk level here, but nothing is unloaded
            aspects = spot.aspects
            flags.append(NO_UNLOADED)
        elif len(aspects) < len(spot.aspects):
            flags.append("Plan A: avoid wind-loaded " + "/".join(sorted(lee & set(spot.aspects))))
    loaded = [a for a in zone.aspects if a in lee]
    if loaded:
        flags.append(f"Wind {storm.wind_mph:.0f} mph from {compass(storm.wind_from_deg)} loading {'/'.join(loaded)}")
    return Assessment(zone, caic, tel, storm, round(max(0.0, min(100.0, pts)), 1), plan, aspects, band, flags)
