import os
import tomllib
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from .zones import Sport


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8-sig", extra="ignore", env_ignore_empty=True
    )

    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    vehicle_info: str | None = None
    sport: Sport = "snowboard"  # scales the flat-exit terrain penalty
    db_path: str = "data/powline.duckdb"
    output_dir: str = "output"
    home_lat: float | None = None  # unset: no radius filter, every zone
    home_lon: float | None = None
    max_radius_mi: float = 110.0
    default_region: str | None = None


def default_resort_region() -> str:
    """POWLINE_RESORT_REGION, else `default_resort_region` in config.toml (POWLINE_CONFIG_FILE overrides the path)."""
    if v := os.environ.get("POWLINE_RESORT_REGION"):
        return v
    path = Path(os.environ.get("POWLINE_CONFIG_FILE") or "~/.config/powline/config.toml").expanduser()
    try:
        v = tomllib.loads(path.read_text(encoding="utf-8-sig")).get("default_resort_region")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        v = None
    return v if isinstance(v, str) and v else "front-range"
