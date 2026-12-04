"""Spring corn: detect a freeze-thaw cycle on the tour day and estimate the aspect softening window."""

import math
from datetime import date

from .analysis import fin
from .models import Forecast
from .zones import M_TO_FT, Zone

REFREEZE_F = 30.0  # overnight min below this = solid refreeze
THAW_F = 33.0  # daytime max at/above this softens the surface
FRESH_IN = 1.0  # this much new snow buries the corn
LAPSE_F_PER_FT = 3.5 / 1000  # standard lapse rate
NO_SUN = "Minimal solar softening — stays firm/winter-like"
# (start, end) decimal hours on a clear spring day, by aspect
WINDOWS = {"E": (9.0, 11.5), "SE": (9.0, 11.5), "S": (10.5, 13.0), "SW": (12.0, 14.5), "W": (12.0, 14.5)}


def _hhmm(h: float) -> str:
    return f"{int(h):02d}:{round(h % 1 * 60):02d}"


def corn_window(fc: Forecast, tour: date, zone: Zone) -> str | None:
    """None when there is no freeze-thaw cycle or softening only starts at/after turnaround.

    Otherwise e.g. "E/SE ~09:00–11:30; S ~10:30–13:00".
    """
    h = fc.hourly
    plan_a_ft = zone.plan_a.elev_m * M_TO_FT
    # shortcut: Open-Meteo is queried at summit_m, so lapse-adjust temps down to Plan A; fetch at plan_a if it matters
    warm = (zone.summit_m - zone.plan_a.elev_m) * M_TO_FT * LAPSE_F_PER_FT
    to_ft = M_TO_FT if fc.hourly_units.get("freezing_level_height") == "m" else 1.0
    day = [i for i, t in enumerate(h.time) if t.date() == tour]
    night = fin(h.temperature_2m[i] + warm for i in day if h.time[i].hour <= 6)
    daytime = [i for i in day if 8 <= h.time[i].hour <= 16]
    if not night or not daytime or min(night) >= REFREEZE_F:
        return None
    if math.fsum(fin(h.snowfall[i] for i in day)) >= FRESH_IN:
        return None
    thaw = [
        h.time[i].hour
        for i in daytime
        if h.temperature_2m[i] + warm >= THAW_F or h.freezing_level_height[i] * to_ft >= plan_a_ft
    ]  # NaN compares False, so missing hours never count as thawed
    if not thaw:
        return None
    sunny = [a for a in zone.plan_a.aspects if a in WINDOWS]
    if not sunny:
        return NO_SUN
    groups: dict[tuple[float, float], list[str]] = {}
    for a in sunny:
        groups.setdefault(WINDOWS[a], []).append(a)
    th, tm = map(int, zone.turnaround.split(":"))
    out = []
    for (s, e), aspects in sorted(groups.items()):
        d = max(0.0, thaw[0] - s)  # a late warm-up pushes the window back
        if s + d < th + tm / 60:  # never suggest softening that starts at/after turnaround
            out.append(f"{'/'.join(aspects)} ~{_hhmm(s + d)}–{_hhmm(e + d)}")
    return "; ".join(out) or None
