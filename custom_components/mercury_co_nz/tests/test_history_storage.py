"""Issue #39: usage history must not be written to the public www/ folder.

Before v2.1.3 the daily/hourly history caches were written to
<config>/www/mercury_daily.json and mercury_hourly.json, which Home Assistant
serves at /local/ WITHOUT authentication. They now live in private storage
(.storage), and existing www/ files are migrated and deleted.
"""

# pylint: disable=protected-access
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from homeassistant.const import CONF_PASSWORD
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mercury_co_nz.const import CONF_EMAIL, DOMAIN
from custom_components.mercury_co_nz.coordinator import (
    DAILY_HISTORY_STORE_KEY,
    HOURLY_HISTORY_STORE_KEY,
    MercuryDataUpdateCoordinator,
)


@pytest.fixture
def config_dir(hass, tmp_path: Path) -> Path:
    """Point HA's config dir at a temp folder so www/ is isolated per test."""
    hass.config.config_dir = str(tmp_path)
    return tmp_path


def _coordinator(hass) -> MercuryDataUpdateCoordinator:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_EMAIL: "user@example.com", CONF_PASSWORD: "hunter2"},
    )
    entry.add_to_hass(hass)
    return MercuryDataUpdateCoordinator(hass, entry, timedelta(minutes=5))


def _recent_hour(hours_ago: int) -> str:
    stamp = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return (stamp - timedelta(hours=hours_ago)).isoformat()


def _api_data() -> dict:
    return {
        "daily_usage_history": [
            {"date": "2026-11-20T00:00:00+13:00", "consumption": 12.5, "cost": 3.4},
        ],
        "temperature_history": [{"date": "2026-11-20T00:00:00+13:00", "temp": 18}],
        "hourly_usage_history": [
            {"datetime": _recent_hour(2), "consumption": 0.5, "cost": 0.15},
        ],
    }


async def test_history_written_to_private_storage_not_www(
    hass, hass_storage, config_dir
) -> None:
    coordinator = _coordinator(hass)

    await coordinator._store_daily_data_json(_api_data())
    await coordinator._store_hourly_data_json(_api_data())

    assert not (config_dir / "www").exists()
    daily = hass_storage[DAILY_HISTORY_STORE_KEY]["data"]
    hourly = hass_storage[HOURLY_HISTORY_STORE_KEY]["data"]
    assert daily["daily_usage"]["2026-11-20"]["consumption"] == 12.5
    assert len(hourly["hourly_usage"]) == 1
    # The old public URL is no longer advertised anywhere.
    assert "endpoint" not in daily["meta"]
    assert "endpoint" not in hourly["meta"]


async def test_history_round_trips_through_storage(hass, hass_storage, config_dir) -> None:
    coordinator = _coordinator(hass)
    await coordinator._store_daily_data_json(_api_data())
    await coordinator._store_hourly_data_json(_api_data())

    daily = await coordinator._load_extended_historical_data()
    hourly = await coordinator._load_extended_hourly_data()

    assert [d["consumption"] for d in daily["extended_daily_usage_history"]] == [12.5]
    assert [t["temp"] for t in daily["extended_temperature_history"]] == [18]
    assert [h["consumption"] for h in hourly["extended_hourly_usage_history"]] == [0.5]


async def test_load_with_empty_storage_returns_nothing(hass, hass_storage, config_dir) -> None:
    coordinator = _coordinator(hass)
    assert await coordinator._load_extended_historical_data() == {}
    assert await coordinator._load_extended_hourly_data() == {}


async def test_legacy_www_files_migrated_then_deleted(hass, hass_storage, config_dir) -> None:
    """Existing users keep their accumulated history, and the public copies
    are removed."""
    www = config_dir / "www"
    www.mkdir()
    (www / "mercury_daily.json").write_text(json.dumps({
        "daily_usage": {"2026-06-01": {
            "date": "2026-06-01", "consumption": 9.9, "cost": 2.5,
            "timestamp": "2026-06-01T00:00:00+12:00", "free_power": False,
        }},
        "temperature": {},
        "meta": {"endpoint": "http://localhost:8123/local/mercury_daily.json"},
    }))
    (www / "mercury_hourly.json").write_text(json.dumps({
        "hourly_usage": {_recent_hour(5): {
            "datetime": _recent_hour(5), "consumption": 0.7, "cost": 0.2,
            "timestamp": _recent_hour(5),
        }},
        "meta": {},
    }))
    (www / "unrelated.png").write_text("keep me")

    coordinator = _coordinator(hass)
    await coordinator._async_migrate_legacy_www_files()

    assert not (www / "mercury_daily.json").exists()
    assert not (www / "mercury_hourly.json").exists()
    assert (www / "unrelated.png").exists()
    daily = hass_storage[DAILY_HISTORY_STORE_KEY]["data"]
    assert daily["daily_usage"]["2026-06-01"]["consumption"] == 9.9
    assert "endpoint" not in daily["meta"]

    # Old history survives into the next merge with fresh API data.
    await coordinator._store_daily_data_json(_api_data())
    merged = (await coordinator._load_extended_historical_data())["extended_daily_usage_history"]
    assert [d["consumption"] for d in merged] == [9.9, 12.5]


async def test_legacy_file_does_not_overwrite_existing_storage(
    hass, hass_storage, config_dir
) -> None:
    """If private storage already has data (e.g. a second config entry already
    migrated), a stale www/ file is just deleted."""
    hass_storage[DAILY_HISTORY_STORE_KEY] = {
        "version": 1,
        "key": DAILY_HISTORY_STORE_KEY,
        "data": {"daily_usage": {"2026-11-01": {"consumption": 1.0}}},
    }
    www = config_dir / "www"
    www.mkdir()
    (www / "mercury_daily.json").write_text(json.dumps({"daily_usage": {"2020-01-01": {}}}))

    coordinator = _coordinator(hass)
    await coordinator._async_migrate_legacy_www_files()

    assert not (www / "mercury_daily.json").exists()
    assert list(hass_storage[DAILY_HISTORY_STORE_KEY]["data"]["daily_usage"]) == ["2026-11-01"]


async def test_corrupt_legacy_file_is_still_removed(hass, hass_storage, config_dir) -> None:
    www = config_dir / "www"
    www.mkdir()
    (www / "mercury_hourly.json").write_text("{not json")

    coordinator = _coordinator(hass)
    await coordinator._async_migrate_legacy_www_files()

    assert not (www / "mercury_hourly.json").exists()
    assert HOURLY_HISTORY_STORE_KEY not in hass_storage


async def test_migration_runs_once_per_coordinator(hass, hass_storage, config_dir) -> None:
    coordinator = _coordinator(hass)
    await coordinator._async_migrate_legacy_www_files()

    www = config_dir / "www"
    www.mkdir()
    (www / "mercury_daily.json").write_text("{}")
    await coordinator._async_migrate_legacy_www_files()

    # Second call is a no-op; a fresh coordinator (next HA start) cleans up.
    assert (www / "mercury_daily.json").exists()
