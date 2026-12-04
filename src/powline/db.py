"""DuckDB cache: CAIC snapshots, SNOTEL daily obs, forecast runs, trip logs."""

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
    red_flags VARCHAR, stance VARCHAR, line_quality INTEGER);
"""


class DB:
    def __init__(self, path: str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(path)
        self.con.execute(SCHEMA)

    def save_caic(self, features: Sequence[CaicFeature], at: datetime) -> None:
        body = "[" + ",".join(f.model_dump_json() for f in features) + "]"
        self.con.execute("INSERT INTO caic_snapshot VALUES (?, ?)", [at, body])

    def load_caic(self) -> list[CaicFeature]:
        row = self.con.execute("SELECT features FROM caic_snapshot ORDER BY fetched_at DESC LIMIT 1").fetchone()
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

    def save_log(self, zone_slug: str, trip: date, snowpack: str, red_flags: str, stance: str, quality: int) -> None:
        self.con.execute(
            "INSERT INTO trip_logs VALUES (?, ?, ?, ?, ?, ?, ?)",
            [datetime.now(), zone_slug, trip, snowpack, red_flags, stance, quality],
        )
