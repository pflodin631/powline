"""Markdown briefing, GPX export, check-in SMS and Telegram text."""

import html
import re
from collections.abc import Iterable
from datetime import date, datetime, timedelta

import gpxpy.gpx
import httpx

from .analysis import Storm, compass
from .config import Settings
from .scoring import INBOUNDS, NO_UNLOADED, Assessment
from .zones import M_TO_FT, Spot, Zone

OVERDUE_BUFFER = timedelta(hours=2)  # alarm = turnaround + buffer to get down and drive out


def ft(m: float) -> int:
    return round(m * M_TO_FT)


def overdue_at(a: Assessment, tour: date) -> datetime:
    h, m = map(int, a.zone.turnaround.split(":"))
    return datetime(tour.year, tour.month, tour.day, h, m) + OVERDUE_BUFFER


def fmt(x: float | None, unit: str = '"') -> str:
    return "n/a" if x is None else f"{x:+.1f}{unit}"


def wind_text(a: Assessment) -> str:
    """e.g. "19 mph W" or "19G34 mph W" when tour-day peak exceeds tour-day mean wind by 10+ mph."""
    s, w, p = a.storm, a.storm.day_wind_mph, a.storm.day_peak_mph
    if w is None or p is None:  # tour day outside the forecast: fall back to the window mean, no gust
        return f"{s.wind_mph:.0f} mph {compass(s.wind_from_deg)}"
    return f"{round(w)}{f'G{round(p)}' if p - w >= 10 else ''} mph {compass(s.wind_from_deg)}"


def ahead_text(w: Storm) -> str:
    """Forward snowfall with the hours it really covers, e.g. '0.3" next 26h (to tour-day 16:00)'."""
    if w.days_out > 1 and w.forward_h == 48:  # full window starts after now, so 'next Nh' would mislabel it
        return f'{w.forward_in:.1f}" in the 48h before the tour'
    return f'{w.forward_in:.1f}" next {w.forward_h}h' + (" (to tour-day 16:00)" if w.forward_h < 48 else "")


def fcst_text(a: Assessment) -> str:
    f = a.forecast_snow_in
    return f'+{f:.0f}" fcst' if f is not None and round(f) > 0 else ""  # round(0.5) == 0: never print +0"


def snow_text(a: Assessment) -> str:
    """e.g. '8" (+0.4" / +0.0")'; base omitted when unknown."""
    t = a.tel
    delta = f"{fmt(t.swe[2])} / {fmt(t.depth[2])}" if t else "n/a"
    return delta if a.base_depth_in is None else f'{a.base_depth_in:.0f}" ({delta})'


def _spot_text(s: Spot) -> str:
    lo, hi = s.slope_deg
    slope = f"{hi}°" if lo == hi else f"{lo}-{hi}°"
    return f"{s.name}: {s.lat:.5f}, {s.lon:.5f}, {ft(s.elev_m):,} ft, slope {slope}"


def _spot(label: str, s: Spot) -> str:
    return f"- **{label}:** {_spot_text(s)}"


def safe_text(a: Assessment) -> str:
    """Safe aspects, or the loaded ones flagged as such when nothing is unloaded."""
    joined = "/".join(a.safe_aspects)
    return f"none unloaded ({joined})" if NO_UNLOADED in a.flags else joined


def aspects_text(a: Assessment) -> str:
    if a.plan == "NONE":
        return "none (no tour recommended)"
    if a.plan == "INBOUNDS":
        return "none outside the ropes"
    return f"{safe_text(a)}; band {ft(a.band_m[0]):,}-{ft(a.band_m[1]):,} ft"


def summary(a: Assessment, tour: date) -> str:
    """Plain-text terminal digest printed by `plan`; the .md keeps the full detail."""
    z, w = a.zone, a.storm
    est = ": CAIC has not published this day yet, recheck the evening before" if a.caic_provisional else ""
    base = "n/a" if a.base_depth_in is None else f'{a.base_depth_in:.0f}"'
    fcst = "n/a" if a.forecast_snow_in is None else f'{a.forecast_snow_in:.1f}"'
    high = "n/a" if a.max_temp_f is None else f"{a.max_temp_f:.0f}°F"
    b_note = " (recommended)" if a.plan == "B" else " (not recommended)" if a.plan == "NONE" else ""
    spots = [("Plan A" + (" (suppressed)" if a.plan != "A" else ""), z.plan_a), ("Plan B" + b_note, z.plan_b)]
    terrain = (
        [f"- Recon pin{' (not recommended)' if a.plan == 'NONE' else ''}: {_spot_text(z.plan_a)}"]
        if z.recon
        else [
            *[f"- {label}: {_spot_text(sp)}" for label, sp in spots if sp is not None],
            f"- Safe aspects: {aspects_text(a)}",
        ]
    )
    return "\n".join(
        [
            f"{z.name}, {tour:%A %b} {tour.day}: score {a.score:.0f}/100, {a.line_label}",
            "",
            f"- Avalanche danger: {a.danger_label}{est}",
            f'- Snow: base {base}. {w.trailing72_in:.1f}" past 72h, {fcst} forecast for the tour day, ' + ahead_text(w),
            f"- Wind and temperature: ridge wind {wind_text(a)} on the day "
            f"(window mean {w.wind_mph:.0f}, max {w.max_wind_mph:.0f}). High {high}.",
            *terrain,
            f"- Times: turnaround {z.turnaround}, overdue alarm {overdue_at(a, tour):%H:%M} MT",
            *[f"- ⚠ {f}" for f in a.flags if f not in a.alerts],
        ]
    )


def checkin_sms(a: Assessment, tour: date, partner: str, s: Settings) -> str:
    z, spot = a.zone, (a.zone.plan_b if a.plan == "B" else a.zone.plan_a)
    head, aspects = ("Recon", "") if a.plan == "RECON" else (f"Plan {a.plan}", f"aspects {safe_text(a)}, ")
    route = (
        a.line_label
        if spot is None or a.plan in ("NONE", "INBOUNDS")
        else f"{head} - {spot.name} at {spot.lat:.5f}, {spot.lon:.5f}, up to {ft(spot.elev_m):,} ft, "
        f"{aspects}turnaround {z.turnaround}."
    )
    contact = " ".join(x for x in (s.emergency_contact_name, s.emergency_contact_phone) if x)
    return (
        f"Powline check-in: {f'{partner} and I are' if partner else 'I am'} touring {z.name} on {tour:%a %b %d}.\n"
        f"Route: {route}\n"
        + (f"Vehicle: {s.vehicle_info}\n" if s.vehicle_info else "")
        + f"HARD OVERDUE ALARM: {overdue_at(a, tour):%a %Y-%m-%d %H:%M} MT. "
        f"If you haven't heard from me by then, call {contact or 'local sheriff / 911'}."
    )


UNVERIFIED = "- **Unverified zone:** check the .gpx pins on CalTopo before touring; coordinates are approximate seeds."


def markdown(a: Assessment, tour: date, partner: str, s: Settings) -> str:
    z, c, t, w = a.zone, a.caic, a.tel, a.storm
    b = "\n".join
    tel = (
        f"SNOTEL (as of {t.as_of}): SWE 24/48/72h {fmt(t.swe[0])} / {fmt(t.swe[1])} / {fmt(t.swe[2])}; "
        f"depth {fmt(t.depth[0])} / {fmt(t.depth[1])} / {fmt(t.depth[2])}; "
        f"new-snow density {'n/a' if t.density_pct is None else f'{t.density_pct:.0f}%'}"
        if t
        else "SNOTEL: no data"
    )
    link = f"\n- Forecast: {c.link}" if c and c.link else ""
    no_go = " **NOT RECOMMENDED**" if a.plan == "NONE" else ""
    return b(
        [
            "---",
            f"date: {tour}",
            f"zone: {z.slug}",
            f"partner: {partner}",
            "tags: [powline, backcountry]",
            "---",
            f"# {z.name}: {tour:%A %Y-%m-%d}",
            "",
            f"Score **{a.score:.0f}/100**, recommended **{a.line_label}**.",
            *(["", *[f"> ⚠ **{x}**" for x in a.alerts]] if a.alerts else []),
            "",
            "## Avalanche & weather",
            f"- **CAIC:** {a.danger_label}. {(c.travel_advice if c else None) or 'No travel advice available.'}{link}",
            f"- {tel}",
            "- Base depth: "
            + ("n/a" if a.base_depth_in is None else f'{a.base_depth_in:.0f}"')
            + ("" if t is None or t.base_swe_in is None else f' ({t.base_swe_in:.1f}" SWE)'),
            f'- Snowfall: {w.trailing72_in:.1f}" past 72h, {ahead_text(w)}',
            "- 24h forecast snow (tour day): "
            + ("n/a" if a.forecast_snow_in is None else f'{a.forecast_snow_in:.1f}"'),
            f"- Peak wind (tour day): {'n/a' if a.day_peak_mph is None else f'{a.day_peak_mph:.0f} mph'}",
            f"- Daytime high / freezing level: {'n/a' if a.max_temp_f is None else f'{a.max_temp_f:.0f}°F'} / "
            f"{'n/a' if a.freezing_level_ft is None else f'{a.freezing_level_ft:,.0f} ft'}"
            + ("" if w.freezing_ft is None else f" (now {w.freezing_ft:,.0f} ft, {w.freezing_trend})"),
            f"- Ridge wind (80 m): {wind_text(a)} tour day; window mean {w.wind_mph:.0f}, max {w.max_wind_mph:.0f}; "
            f"mean temp {'n/a' if w.temp_f is None else f'{w.temp_f:.0f}°F'}",
            *[f"- ⚠ {f}" for f in a.flags if f not in a.alerts],
            "",
            *(["## Recon spot", _spot("Recon pin (<30°)", z.plan_a) + no_go] if z.recon else ["## Plans"]),
            *(
                []
                if z.recon
                else [_spot("Plan A (steep, ≥30°)", z.plan_a) + (" **SUPPRESSED**" if a.plan != "A" else "")]
            ),
            *(
                [_spot("Plan B (<30° gladed)", z.plan_b) + (" **RECOMMENDED**" if a.plan == "B" else no_go)]
                if z.plan_b
                else []
            ),
            *(
                [f"- **{INBOUNDS}:** {z.resort_pass or 'the'} resort; stay on patrolled terrain only"]
                if a.plan == "INBOUNDS"
                else []
            ),
            *([] if z.recon else [f"- Safe aspects: {aspects_text(a)}"]),
            f"- Turnaround: {z.turnaround} MT (hard)",
            f"- Overdue alarm: {overdue_at(a, tour):%H:%M} MT",
            *([f"- Parking: {z.parking}"] if z.parking else []),
            *([f"- Local beta: {z.local_beta}"] if z.local_beta else []),
            *([] if z.verified else [UNVERIFIED]),
            *(["", "## Tactical notes", *[f"- {n}" for n in a.tactical_notes]] if a.tactical_notes else []),
            "",
            "## Safety check-in SMS",
            "```",
            checkin_sms(a, tour, partner, s),
            "```",
            "",
        ]
    )


def _waypoints(g: gpxpy.gpx.GPX, z: Zone, prefix: str = "") -> None:
    for label, sp in (("Recon" if z.recon else "Plan A", z.plan_a), ("Plan B", z.plan_b)):
        if sp is not None:
            g.waypoints.append(
                gpxpy.gpx.GPXWaypoint(
                    latitude=sp.lat,
                    longitude=sp.lon,
                    elevation=sp.elev_m,
                    name=f"{prefix}{label}: {sp.name}",
                    description=f"{ft(sp.elev_m)} ft",
                )
            )


def gpx(a: Assessment, tour: date) -> str:
    g = gpxpy.gpx.GPX()
    g.name = f"{tour} {a.zone.name}"
    _waypoints(g, a.zone)
    return g.to_xml()


def export_gpx(zones: Iterable[Zone]) -> str:
    """Plan A / Plan B / recon pins for many zones in one file; names carry the zone so CalTopo labels stay unique."""
    g = gpxpy.gpx.GPX()
    g.name = "powline"
    for z in zones:
        _waypoints(g, z, f"{z.name} ")
    return g.to_xml()


def alert_lines(rows: list[Assessment]) -> list[str]:
    by: dict[str, list[str]] = {}
    for a in rows:
        for f in a.alerts:
            by.setdefault(f, []).append(a.zone.name)
    return [f"⚠ {f}: {', '.join(z) if len(z) < len(rows) else 'all zones'}" for f, z in by.items()]


def _e(x: str) -> str:
    return html.escape(x, quote=False)


def plain(text: str) -> str:
    """Telegram HTML -> readable plain text for the console preview."""
    return html.unescape(re.sub(r"</?(b|code)>", "", text))


def _card(i: int, a: Assessment) -> list[str]:
    s, lvl = a.storm, a.danger_label
    caic = f"CAIC {lvl.split()[0]} {lvl.split()[1][:3]}" if lvl[0].isdigit() else lvl
    caic += " (est)" if a.caic_provisional else ""
    swe = a.tel.swe[2] if a.tel else None
    snow = [f'{swe:+.1f}" SWE'] if swe else []  # omit None and 0.0
    if x := fcst_text(a):
        snow.append(x)
    base = [] if a.base_depth_in is None else [f'Base: {a.base_depth_in:.0f}"']
    stats = [caic, wind_text(a), *base, *snow]
    lines = [
        f"<b>{i}. {_e(a.zone.name)} ({a.score:.0f})</b> · <code>{_e(a.line_label)}</code>",
        "   " + " · ".join(stats),
    ]
    warn = (["Wind slab (>25 mph during/after snowfall)"] if s.slab_risk else []) + [
        f for f in a.flags if "suppressed" in f and "wind" not in f.lower()
    ]
    if warn:
        lines.append(
            "   ⚠️ "
            + _e("; ".join(warn))
            + {"B": " → Plan B", "NONE": " → no tour", "INBOUNDS": " → stay inbounds"}.get(a.plan, "")
        )
    return lines


def telegram_text(days: list[tuple[date, list[Assessment]]], top: int = 3) -> str:
    """Telegram parse_mode=HTML message, one section per day (all dynamic text escaped)."""
    lines = [f"<b>powline: {' + '.join(f'{d:%a %Y-%m-%d}' for d, _ in days)}</b>"]
    for tour, rows in days:
        lines += ["", f"<b>{tour:%A}</b>", *map(_e, alert_lines(rows))]
        for i, a in enumerate(rows[:top], 1):
            lines += _card(i, a)
    lines.append("")
    lines.append(_e("Check CAIC before you go. Plan B = sheltered <30° fallback (verify terrain)."))
    return "\n".join(lines)


def send_telegram(s: Settings, text: str) -> bool:
    """False (no network call) when credentials are not configured."""
    if not (s.telegram_bot_token and s.telegram_chat_id):
        return False
    r = httpx.post(
        f"https://api.telegram.org/bot{s.telegram_bot_token}/sendMessage",
        json={"chat_id": s.telegram_chat_id, "text": text, "parse_mode": "HTML"},
        timeout=15,
    )
    r.raise_for_status()
    return True
