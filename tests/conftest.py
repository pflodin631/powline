import json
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


def jraw(name: str) -> list[dict[str, object]]:
    return json.loads(raw(name))  # type: ignore[no-any-return]


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.chdir(tmp_path)
    for k in Settings.model_fields:
        monkeypatch.delenv(k.upper(), raising=False)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data" / "p.duckdb"))
    monkeypatch.setenv("OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("VEHICLE_INFO", "Green Subaru Outback CO ABC123")
    monkeypatch.setenv("EMERGENCY_CONTACT_NAME", "Sam")
    monkeypatch.setenv("EMERGENCY_CONTACT_PHONE", "555-0100")
    yield tmp_path
