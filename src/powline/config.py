from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    vehicle_info: str | None = None
    db_path: str = "data/powline.duckdb"
    output_dir: str = "output"
    home_lat: float = 39.7555  # Golden, CO
    home_lon: float = -105.2211
    max_radius_mi: float = 110.0
    default_region: str | None = None
