from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

import pytest

from powline.config import Settings

FIX = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 3, 12, 0)  # fixtures were recorded this day (America/Denver)
TOUR = date(2026, 12, 5)


def raw(name: str) -> bytes:
    return (FIX / name).read_bytes()


@pytest.fixture(autouse=True)
def no_user_zones(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Never read the developer's real ~/.config/powline/zones.toml."""
    monkeypatch.setenv("POWLINE_ZONES_FILE", str(tmp_path / "zones.toml"))
    monkeypatch.setenv("POWLINE_CONFIG_FILE", str(tmp_path / "config.toml"))
    monkeypatch.delenv("POWLINE_RESORT_REGION", raising=False)


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("powline.cli.FORECAST_DAYS", 7)  # fixtures only hold 7 forecast days
    for k in Settings.model_fields:
        monkeypatch.delenv(k.upper(), raising=False)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data" / "p.duckdb"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("HOME_LAT", "39.74")  # Denver: radius tests see the Front Range set
    monkeypatch.setenv("HOME_LON", "-104.99")
    monkeypatch.setenv("VEHICLE_INFO", "Silver sedan, plate ABC-123")
    monkeypatch.setenv("EMERGENCY_CONTACT_NAME", "Sam")
    monkeypatch.setenv("EMERGENCY_CONTACT_PHONE", "555-0100")
    yield tmp_path
