"""Deterministic 0-100 zone score with hard avalanche-safety overrides."""

from dataclasses import dataclass, field

from .analysis import SLAB_WIND_MPH, Storm, Tel, compass, fresh_weight, wind_aspects
from .models import CaicProps
from .zones import M_TO_FT, Sport, Zone

DANGER_NAMES = {1: "Low", 2: "Moderate", 3: "Considerable", 4: "High", 5: "Extreme"}
UNKNOWN_DANGER = "No CAIC rating"
EXPIRED = "CAIC rating expired"
BEYOND_CAIC = "Tour day beyond CAIC's reach — no avalanche rating"
STALE_FORECAST = "Forecast >12h old — run sync"
STALE_SNOTEL = "SNOTEL telemetry stale (>48h)"
NO_TOUR = "NO TOUR — High/Extreme danger (avoid avalanche terrain)"
NO_TOUR_NO_RATING = "NO TOUR — no current CAIC rating"
NO_TOUR_NO_B = "NO TOUR — Plan A suppressed and no Plan B"
INBOUNDS = "Stay inbounds"
RECON = "Recon (<30°)"
NO_RATING_RECON = "No current CAIC rating: no tour until CAIC publishes one"
NO_TOUR_FLAG = "High/Extreme: avoid avalanche terrain, consider not going"
NO_UNLOADED = "Every Plan A aspect is wind-loaded: no unloaded option, assess slabs carefully"
# flags that must be shown prominently
ALERTS = {EXPIRED, BEYOND_CAIC, STALE_FORECAST, STALE_SNOTEL, NO_TOUR_FLAG, NO_UNLOADED}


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
    plan: str  # "A", "B", "INBOUNDS" (gate zone, stay in the resort), "RECON" (conditions-only spot) or "NONE"
    safe_aspects: tuple[str, ...]
    band_m: tuple[int, int]
    flags: list[str] = field(default_factory=list)
    caic_provisional: bool = False  # Sunday rating carried forward from the latest published one
    corn_window: str | None = None  # spring freeze-thaw softening window (corn.py), None = no corn cycle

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
        est = " (est)" if self.caic_provisional else ""
        return f"{lvl} {DANGER_NAMES[lvl]}{est}" if lvl in DANGER_NAMES else UNKNOWN_DANGER

    @property
    def tactical_notes(self) -> tuple[str, ...]:
        if self.zone.recon:  # every note below is about Plan A terrain
            return ()
        s, spot = self.storm, self.zone.plan_a
        lee, _ = wind_aspects(s.wind_mph, s.wind_from_deg)
        loaded = [x for x in spot.aspects if x in lee]  # lee is empty below 10 mph; slab risk implies >25
        safe = [x for x in spot.aspects if x not in loaded]
        notes: list[str] = []
        if self.plan == "A" and loaded:
            d = compass(s.wind_from_deg)
            notes.append(
                f"{d} wind loads {'/'.join(loaded)} terrain — stick to unloaded {'/'.join(safe)} aspects."
                if safe
                else f"{d} wind loads all Plan A aspects ({'/'.join(loaded)}) — favor treed edges/scoured ribs "
                "and watch convex rollovers."
            )
        fl, tmax = self.freezing_level_ft, self.max_temp_f
        if (fl is not None and fl > spot.elev_m * M_TO_FT) or (tmax is not None and tmax >= 34.0):
            notes.append("Freezing level rises above Plan A — tour early before solar aspects crust over.")
        if self.plan == "A" and self.corn_window:  # suppressed terrain never gets a "go" cue
            notes.append(f"Optimal corn window: {self.corn_window}")
        return tuple(notes)

    @property
    def line_label(self) -> str:
        if self.plan == "NONE":  # High+, or a missing rating / no Plan B at lower danger
            lvl = self.caic.danger_level if self.caic else 0
            return NO_TOUR if lvl >= 4 else NO_TOUR_NO_RATING if lvl not in DANGER_NAMES else NO_TOUR_NO_B
        return {"A": "Plan A (steep)", "B": "Plan B (<30° trees)", "INBOUNDS": INBOUNDS, "RECON": RECON}[self.plan]

    @property
    def alerts(self) -> list[str]:
        return [f for f in self.flags if f in ALERTS]


def assess(zone: Zone, caic: CaicProps | None, tel: Tel | None, storm: Storm, sport: Sport = "snowboard") -> Assessment:
    lvl = caic.danger_level if caic else -1
    lee, _ = wind_aspects(storm.wind_mph, storm.wind_from_deg)
    # Fail safe: no usable rating is treated like Considerable.
    suppress_a = lvl < 1 or lvl >= 3
    all_loaded = bool(lee) and set(zone.plan_a.aspects) <= lee
    flags: list[str] = []
    if lvl not in DANGER_NAMES:
        flags.append(
            NO_RATING_RECON if zone.recon else "No current CAIC rating: treating as Considerable, Plan A suppressed"
        )
    elif suppress_a and not zone.recon:
        flags.append(f"CAIC {DANGER_NAMES[lvl]}: steep/above-treeline Plan A suppressed")
    if storm.slab_risk:
        flags.append(f"High wind-slab risk: ridge wind >{SLAB_WIND_MPH:.0f} mph during/after snowfall")

    if storm.slab_risk and all_loaded and not suppress_a and not zone.recon:
        suppress_a = True
        flags.append("Every Plan A aspect is wind-loaded under active slab risk: Plan A suppressed")
    swe72 = tel.swe[2] if tel and tel.swe[2] is not None else None
    depth72 = tel.depth[2] if tel and tel.depth[2] is not None else None
    fresh = fresh_weight(storm.days_out)
    new_in = max(depth72 or 0.0, storm.trailing72_in) * fresh + storm.forward_in
    swe_in = (swe72 * fresh if swe72 is not None else 0.1 * max(depth72 or 0.0, storm.trailing72_in) * fresh) + (
        0.1 * storm.forward_in
    )
    # depth and water equivalent are two views of one storm: average them, don't add them.
    # Wind loading earns no points: it only shapes which aspects are safe (plan, tactical notes).
    pts = 55 * (min(1.0, new_in / 12) + min(1.0, max(swe_in, 0.0) / 1.2)) / 2
    if storm.temp_f is not None:
        pts += 20 * min(1.0, max(0.0, (32 - storm.temp_f) / 17))
    pts += 2.5 * zone.terrain_score(sport)
    base = tel.base_depth_in if tel else None
    if penalty := thin_base_penalty(base):
        pts -= penalty
        flags.append(f'Thin base ({base:.0f}"): early-season coverage penalty -{penalty}')
    if suppress_a and zone.gate:  # patrolled terrain stays open: small flat penalty
        pts -= 4
    elif suppress_a:  # danger penalty, halved when Plan B is sheltered trees
        pts -= 8 * ((lvl if lvl > 2 else 3) - 2) * (0.5 if zone.sheltered_b else 1.0)

    if zone.recon:  # no Plan A/B to pick between: conditions only, NO TOUR on a missing/expired rating or High+
        plan = "NONE" if lvl >= 4 or lvl not in DANGER_NAMES else "RECON"
        aspects, band = tuple[str, ...](), (zone.plan_a.elev_m, zone.plan_a.elev_m)
        if lvl >= 4:
            flags.append(NO_TOUR_FLAG)
    elif suppress_a and zone.gate:  # staying inside the ropes avoids avalanche terrain, even at High
        plan, aspects, band = "INBOUNDS", tuple[str, ...](), (zone.plan_a.elev_m, zone.plan_a.elev_m)
    elif lvl >= 4 or (suppress_a and zone.plan_b is None):
        plan, aspects, band = "NONE", tuple[str, ...](), (zone.plan_a.elev_m, zone.plan_a.elev_m)
        if lvl >= 4:
            flags.append(NO_TOUR_FLAG)
    elif suppress_a and zone.plan_b is not None:
        plan, spot = "B", zone.plan_b
        aspects = spot.aspects
        band = (min(spot.elev_m, zone.treeline_m), max(spot.elev_m, zone.treeline_m))
    else:
        plan, spot = "A", zone.plan_a
        aspects = tuple(a for a in spot.aspects if a not in lee)
        if zone.plan_b:
            low = zone.plan_b.elev_m
        else:
            low = zone.exit_elev_m if zone.exit_elev_m is not None else zone.treeline_m
        band = (min(low, spot.elev_m), max(low, spot.elev_m))
        if not aspects:  # loading is below slab-risk level here, but nothing is unloaded
            aspects = spot.aspects
            flags.append(NO_UNLOADED)
        elif len(aspects) < len(spot.aspects):
            flags.append("Plan A: avoid wind-loaded " + "/".join(sorted(lee & set(spot.aspects))))
    loaded = [a for a in zone.aspects if a in lee]
    if loaded:
        flags.append(
            f"Window-mean wind {storm.wind_mph:.0f} mph from {compass(storm.wind_from_deg)} loading {'/'.join(loaded)}"
        )
    return Assessment(zone, caic, tel, storm, round(max(0.0, min(100.0, pts)), 1), plan, aspects, band, flags)
