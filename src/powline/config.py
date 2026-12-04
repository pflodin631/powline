from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    vehicle_info: str | None = None
    sport: Literal["snowboard", "ski"] = "snowboard"  # scales the flat-exit terrain penalty
    db_path: str = "data/powline.duckdb"
    output_dir: str = "output"
    home_lat: float | None = None  # unset: no radius filter, every zone
    home_lon: float | None = None
    max_radius_mi: float = 110.0
    default_region: str | None = None
