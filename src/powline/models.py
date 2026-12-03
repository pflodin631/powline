"""Strict pydantic schemas for the three upstream APIs."""

import math
from datetime import date, datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

DENVER = ZoneInfo("America/Denver")


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", populate_by_name=True)


# --- CAIC (api.avalanche.org map-layer) ---------------------------------------
class CaicProps(_Strict):
    danger_level: int
    danger: str | None = None
    travel_advice: str | None = None
    start_date: str | None = None
    end_date: datetime | None = None
    link: str | None = None

    @field_validator("end_date", mode="before")
    @classmethod
    def _aware(cls, v: object) -> object:
        # CAIC sends naive America/Denver timestamps; make them timezone-aware.
        if isinstance(v, str):
            d = datetime.fromisoformat(v)
            return d if d.tzinfo else d.replace(tzinfo=DENVER)
        return v


class CaicFeature(_Strict):
    properties: CaicProps
    geometry: dict[str, object]


# --- NRCS AWDB ----------------------------------------------------------------
class Station(_Strict):
    triplet: str = Field(alias="stationTriplet")
    state_code: str = Field(alias="stateCode")
    network_code: str = Field(alias="networkCode")
    name: str
    latitude: float
    longitude: float
    elevation: float  # feet
    end_date: str | None = Field(default=None, alias="endDate")


class DayObs(BaseModel):
    day: date
    wteq: float | None = None  # SWE, inches
    snwd: float | None = None  # snow depth, inches
    tobs: float | None = None  # observed air temp, deg F


class _AwdbValue(_Strict):
    date: str
    value: float | None = None


class _AwdbElement(_Strict):
    elementCode: str


class _AwdbSeries(_Strict):
    stationElement: _AwdbElement
    values: list[_AwdbValue] = []


class AwdbStation(_Strict):
    stationTriplet: str
    data: list[_AwdbSeries] = []


# --- Open-Meteo ---------------------------------------------------------------
class Hourly(_Strict):
    time: list[datetime]
    snowfall: list[float]  # inches
    precipitation: list[float]  # inches
    temperature_2m: list[float]  # deg F
    freezing_level_height: list[float]
    wind_speed_80m: list[float]  # mph
    wind_direction_80m: list[float]  # deg, direction wind blows FROM
    wind_gusts_10m: list[float]  # mph

    @field_validator("*", mode="before")
    @classmethod
    def _null_to_nan(cls, v: object) -> object:
        # Open-Meteo returns null for missing hours; analysis helpers skip NaN.
        if isinstance(v, list):
            # Open-Meteo times are "YYYY-MM-DDTHH:MM" (no seconds), which strict datetime parsing rejects.
            return [math.nan if x is None else datetime.fromisoformat(x) if isinstance(x, str) else x for x in v]
        return v


class Forecast(_Strict):
    hourly: Hourly
    hourly_units: dict[str, str] = {}
