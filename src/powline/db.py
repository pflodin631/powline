"""DuckDB cache: CAIC snapshots, SNOTEL daily obs, forecast runs, watch alerts, tour logs."""

from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

import duckdb
from pydantic import TypeAdapter

from .models import CaicFeature, DayObs, Forecast, Station

SCHEMA = """
CREATE TABLE IF NOT EXISTS caic_snapshot (fetched_at TIMESTAMP, features VARCHAR);
CREATE TABLE IF NOT EXISTS stations (zone_slug VARCHAR PRIMARY KEY, triplet VARCHAR, name VARCHAR,
    lat DOUBLE, lon DOUBLE, elev_ft DOUBLE);
ALTER TABLE stations ADD COLUMN IF NOT EXISTS zone_lat DOUBLE;  -- NULL on legacy rows: re-resolved on next sync
ALTER TABLE stations ADD COLUMN IF NOT EXISTS zone_lon DOUBLE;
CREATE TABLE IF NOT EXISTS snotel_obs (triplet VARCHAR, day DATE, wteq DOUBLE, snwd DOUBLE, tobs DOUBLE,
    PRIMARY KEY (triplet, day));
CREATE TABLE IF NOT EXISTS forecast_runs (fetched_at TIMESTAMP, zone_slug VARCHAR, payload VARCHAR);
CREATE TABLE IF NOT EXISTS trip_logs (logged_at TIMESTAMP, zone_slug VARCHAR, trip_date DATE, snowpack VARCHAR,
    red_flags VARCHAR, stance VARCHAR, line_quality INTEGER);  -- legacy prompt-driven log, kept for its data
CREATE TABLE IF NOT EXISTS watch_alerts (alert_date DATE, zone_slug VARCHAR, trigger_type VARCHAR, sent_at TIMESTAMP,
    PRIMARY KEY (alert_date, zone_slug, trigger_type));
CREATE TABLE IF NOT EXISTS resort_reports (slug VARCHAR, fetched_at TIMESTAMP, reported_base_in DOUBLE,
    snow_24h_in DOUBLE, snow_72h_in DOUBLE, lifts_open DOUBLE, lifts_total DOUBLE, runs_open DOUBLE,
    runs_total DOUBLE, PRIMARY KEY (slug, fetched_at));
CREATE SEQUENCE IF NOT EXISTS tour_logs_id;
CREATE TABLE IF NOT EXISTS tour_logs (id INTEGER PRIMARY KEY DEFAULT nextval('tour_logs_id'), logged_at TIMESTAMP,
    tour_date DATE, zone_slug VARCHAR, plan_ridden VARCHAR, snow_quality INTEGER, notes VARCHAR,
    predicted_score DOUBLE, caic_level INTEGER, base_depth_in DOUBLE, swe_72h_in DOUBLE, day_wind_mph DOUBLE,
    forecast_snow_in DOUBLE);
"""

TOUR_LOG_COLS = (
    "logged_at", "tour_date", "zone_slug", "plan_ridden", "snow_quality", "notes", "predicted_score", "caic_level",
    "base_depth_in", "swe_72h_in", "day_wind_mph", "forecast_snow_in",
)  # fmt: skip


RESORT_REPORT_COLS = (
    "reported_base_in", "snow_24h_in", "snow_72h_in", "lifts_open", "lifts_total", "runs_open", "runs_total",
)  # fmt: skip


class DB:
    def __init__(self, path: str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(path)
        self.con.execute(SCHEMA)

    def save_caic(self, features: Sequence[CaicFeature], at: datetime) -> None:
        body = "[" + ",".join(f.model_dump_json() for f in features) + "]"
        self.con.execute("INSERT INTO caic_snapshot VALUES (?, ?)", [at, body])

    def load_caic(self, hours_back: int = 0) -> list[CaicFeature]:
        """Latest snapshot, or the latest one at least hours_back older than it (~one CAIC issuance for 20)."""
        q = """SELECT features FROM caic_snapshot
            WHERE fetched_at <= (SELECT max(fetched_at) FROM caic_snapshot) - to_hours(?)
            ORDER BY fetched_at DESC LIMIT 1"""
        row = self.con.execute(q, [hours_back]).fetchone()
        if not row:
            return []
        return TypeAdapter(list[CaicFeature]).validate_json(str(row[0]))

    def save_station(self, zone_slug: str, zone_lat: float, zone_lon: float, s: Station | None) -> None:
        """None caches "no station near this zone" so the station list is not fetched again."""
        row = ["NONE", "", 0, 0, 0] if s is None else [s.triplet, s.name, s.latitude, s.longitude, s.elevation]
        self.con.execute(
            "INSERT OR REPLACE INTO stations VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [zone_slug, *row, zone_lat, zone_lon]
        )

    def station_known(self, zone_slug: str, zone_lat: float, zone_lon: float) -> bool:
        """True only if the cached lookup was made for these exact zone coordinates."""
        q = "SELECT 1 FROM stations WHERE zone_slug = ? AND zone_lat = ? AND zone_lon = ?"
        return self.con.execute(q, [zone_slug, zone_lat, zone_lon]).fetchone() is not None

    def station_for(self, zone_slug: str) -> tuple[str, str] | None:
        row = self.con.execute(
            "SELECT triplet, name FROM stations WHERE zone_slug = ? AND triplet != 'NONE'", [zone_slug]
        ).fetchone()
        return (str(row[0]), str(row[1])) if row else None

    def save_obs(self, triplet: str, obs: Sequence[DayObs]) -> None:
        for o in obs:
            self.con.execute(
                "INSERT OR REPLACE INTO snotel_obs VALUES (?, ?, ?, ?, ?)", [triplet, o.day, o.wteq, o.snwd, o.tobs]
            )

    def load_obs(self, triplet: str) -> list[DayObs]:
        rows = self.con.execute(
            "SELECT day, wteq, snwd, tobs FROM snotel_obs WHERE triplet = ? ORDER BY day", [triplet]
        ).fetchall()
        return [DayObs(day=r[0], wteq=r[1], snwd=r[2], tobs=r[3]) for r in rows]

    def save_forecast(self, zone_slug: str, payload: str, at: datetime) -> None:
        self.con.execute("INSERT INTO forecast_runs VALUES (?, ?, ?)", [at, zone_slug, payload])

    def load_forecast(self, zone_slug: str) -> tuple[Forecast, datetime] | None:
        row = self.con.execute(
            "SELECT payload, fetched_at FROM forecast_runs WHERE zone_slug = ? ORDER BY fetched_at DESC LIMIT 1",
            [zone_slug],
        ).fetchone()
        return (Forecast.model_validate_json(str(row[0])), row[1]) if row else None

    def prune(self, before: datetime) -> None:
        """Drop CAIC and forecast snapshots fetched before `before` (frequent watch runs grow both fast)."""
        self.con.execute("DELETE FROM caic_snapshot WHERE fetched_at < ?", [before])
        self.con.execute("DELETE FROM forecast_runs WHERE fetched_at < ?", [before])
        self.con.execute("DELETE FROM resort_reports WHERE fetched_at < ?", [before])

    def save_reports(self, reports: dict[str, dict[str, float | None]], at: datetime) -> None:
        for slug, r in reports.items():
            self.con.execute(
                "INSERT OR REPLACE INTO resort_reports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [slug, at, *r.values()]
            )

    def load_report(self, slug: str) -> dict[str, float | None] | None:
        cols = RESORT_REPORT_COLS
        row = self.con.execute(
            f"SELECT {', '.join(cols)} FROM resort_reports WHERE slug = ? ORDER BY fetched_at DESC LIMIT 1", [slug]
        ).fetchone()
        return dict(zip(cols, row, strict=True)) if row else None

    def alert_sent(self, day: date, zone_slug: str, trigger: str) -> bool:
        q = "SELECT 1 FROM watch_alerts WHERE alert_date = ? AND zone_slug = ? AND trigger_type = ?"
        return self.con.execute(q, [day, zone_slug, trigger]).fetchone() is not None

    def record_alert(self, day: date, zone_slug: str, trigger: str, at: datetime) -> None:
        self.con.execute("INSERT OR IGNORE INTO watch_alerts VALUES (?, ?, ?, ?)", [day, zone_slug, trigger, at])

    def save_tour_log(self, row: dict[str, object]) -> None:
        """row keys: TOUR_LOG_COLS (missing telemetry as None)."""
        cols = ", ".join(TOUR_LOG_COLS)
        q = f"INSERT INTO tour_logs ({cols}) VALUES ({', '.join('?' * len(TOUR_LOG_COLS))})"
        self.con.execute(q, [row.get(c) for c in TOUR_LOG_COLS])

    def tour_logs(self) -> list[dict[str, object]]:
        cols = ("id", *TOUR_LOG_COLS)
        rows = self.con.execute(f"SELECT {', '.join(cols)} FROM tour_logs ORDER BY tour_date, id").fetchall()
        return [dict(zip(cols, r, strict=True)) for r in rows]
