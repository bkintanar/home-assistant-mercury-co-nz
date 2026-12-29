"""Unit tests for the Mercury Energy NZ statistics importer."""

# pylint: disable=protected-access
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.const import UnitOfEnergy
from homeassistant.util.unit_conversion import EnergyConverter

from custom_components.mercury_co_nz.const import DOMAIN
from custom_components.mercury_co_nz.statistics import MercuryStatisticsImporter

# Same regex the recorder enforces (recorder/statistics.py:VALID_STATISTIC_ID).
VALID_STATISTIC_ID = re.compile(r"^(?!.+__)(?!_)[\da-z_]+(?<!_):(?!_)[\da-z_]+(?<!_)$")
NZ = ZoneInfo("Pacific/Auckland")


def _consume_coro(coro):
    """Drop a coroutine without awaiting it (silences ResourceWarning in pure tests)."""
    coro.close()
    return None


def _make_importer():
    """Construct an importer with a minimal mock hass that doesn't schedule tasks."""
    hass = MagicMock()
    hass.async_create_task = _consume_coro
    hass.config = MagicMock()
    hass.config.currency = "NZD"
    return MercuryStatisticsImporter(hass, "test@example.com")


# ----------------------------------------------------------------------------
# Pure-helper tests (no `hass` fixture needed)
# ----------------------------------------------------------------------------


def test_build_id_prefix_strips_dashes() -> None:
    assert (
        MercuryStatisticsImporter._build_id_prefix("0012345-67", "abc") == "0012345_67"
    )


def test_build_id_prefix_strips_dots() -> None:
    assert MercuryStatisticsImporter._build_id_prefix("acc.001", "abc") == "acc_001"


def test_build_id_prefix_lowercases() -> None:
    assert MercuryStatisticsImporter._build_id_prefix("ACC123", "abc") == "acc123"


def test_build_id_prefix_falls_back_to_email_hash() -> None:
    assert (
        MercuryStatisticsImporter._build_id_prefix(None, "abcdef12") == "acct_abcdef12"
    )
    assert MercuryStatisticsImporter._build_id_prefix("", "abcdef12") == "acct_abcdef12"


def test_build_metadata_energy_uses_kwh_unit_class() -> None:
    importer = _make_importer()
    energy_meta, _ = importer._build_metadata("acc123")
    assert energy_meta["unit_class"] == EnergyConverter.UNIT_CLASS
    assert energy_meta["unit_of_measurement"] == UnitOfEnergy.KILO_WATT_HOUR
    assert energy_meta["mean_type"] == StatisticMeanType.NONE
    assert energy_meta["has_sum"] is True


def test_build_metadata_cost_uses_nzd_no_unit_class() -> None:
    importer = _make_importer()
    _, cost_meta = importer._build_metadata("acc123")
    assert cost_meta["unit_class"] is None
    assert cost_meta["unit_of_measurement"] == "NZD"
    assert cost_meta["mean_type"] == StatisticMeanType.NONE
    assert cost_meta["has_sum"] is True


def test_build_metadata_source_matches_domain() -> None:
    importer = _make_importer()
    energy_meta, cost_meta = importer._build_metadata("acc123")
    assert energy_meta["source"] == DOMAIN
    assert cost_meta["source"] == DOMAIN


def test_build_metadata_statistic_id_matches_regex() -> None:
    importer = _make_importer()
    energy_meta, cost_meta = importer._build_metadata("acc123")
    assert VALID_STATISTIC_ID.match(energy_meta["statistic_id"]) is not None
    assert VALID_STATISTIC_ID.match(cost_meta["statistic_id"]) is not None


def test_build_metadata_name_matches_readme_template() -> None:
    """README documents the picker labels — they must match what _build_metadata writes."""
    importer = _make_importer()
    energy_meta, cost_meta = importer._build_metadata("acc123")
    assert energy_meta["name"] == "Mercury acc123 consumption"
    assert cost_meta["name"] == "Mercury acc123 cost"


def test_hourly_split_normal_day_24_entries() -> None:
    """A normal NZST day (no DST transition) produces 24 hourly entries."""
    records = [{"date": "2026-05-15T00:00:00", "consumption": 24.0, "cost": 12.0}]
    energy, cost, null = MercuryStatisticsImporter._build_hourly_entries(
        records, [], 0.0, 0.0, -1.0
    )
    assert len(energy) == 24
    assert len(cost) == 24
    assert null == 0
    # NZ midnight 2026-05-15 (NZST = UTC+12) -> 2026-05-14 12:00 UTC.
    assert energy[0]["start"] == datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)
    # 24 kWh / 24 h = 1.0 kWh per hour.
    assert energy[0]["state"] == pytest.approx(1.0)
    assert cost[0]["state"] == pytest.approx(0.5)
    # Sums increase monotonically; final sum equals the daily total.
    sums = [e["sum"] for e in energy]
    assert sums == sorted(sums)
    assert sums[-1] == pytest.approx(24.0)


def test_hourly_split_dst_end_25_hour_day() -> None:
    """First Sunday of April 2026 — NZDT ends, clocks go back, 25-hour day."""
    records = [{"date": "2026-04-05T00:00:00", "consumption": 25.0, "cost": 12.5}]
    energy, _cost, _ = MercuryStatisticsImporter._build_hourly_entries(
        records, [], 0.0, 0.0, -1.0
    )
    assert len(energy) == 25, f"expected 25 entries on DST-end day, got {len(energy)}"
    assert energy[0]["state"] == pytest.approx(1.0)
    # Last entry must NOT cross into the next NZ-local day.
    next_midnight_utc = datetime(2026, 4, 6, 0, 0, tzinfo=NZ).astimezone(timezone.utc)
    assert energy[-1]["start"] < next_midnight_utc


def test_hourly_split_dst_start_23_hour_day() -> None:
    """Last Sunday of September 2026 — NZDT begins, clocks spring forward, 23-hour day."""
    records = [{"date": "2026-09-27T00:00:00", "consumption": 23.0, "cost": 11.5}]
    energy, _cost, _ = MercuryStatisticsImporter._build_hourly_entries(
        records, [], 0.0, 0.0, -1.0
    )
    assert len(energy) == 23, f"expected 23 entries on DST-start day, got {len(energy)}"
    assert energy[0]["state"] == pytest.approx(1.0)


def test_hourly_split_skips_already_imported() -> None:
    """Cutoff is the timestamp of the last imported slot; that slot AND
    everything before it are already represented in the recorder's
    cumulative `sum` baseline, so emitting them would compound.

    v1.5.2 fix: the at-cutoff slot is excluded along with pre-cutoff slots.
    """
    records = [
        {"date": "2026-05-14T00:00:00", "consumption": 24.0, "cost": 12.0},
        {"date": "2026-05-15T00:00:00", "consumption": 24.0, "cost": 12.0},
    ]
    # Cutoff = start of 2026-05-15 (NZ midnight = 2026-05-14 12:00 UTC).
    cutoff = datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc).timestamp()
    energy, _cost, _ = MercuryStatisticsImporter._build_hourly_entries(
        records, [], 0.0, 0.0, cutoff
    )
    # All 2026-05-14 hours: strictly before cutoff → skipped.
    # 2026-05-15 hour at exactly cutoff: skipped (already imported).
    # Remaining 23 hours of 2026-05-15: emitted.
    assert len(energy) == 23
    assert energy[0]["start"] > datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)


def test_hourly_split_counts_null_records() -> None:
    """Records with None consumption or cost are counted (not silently dropped)."""
    records = [
        {"date": "2026-05-15T00:00:00", "consumption": None, "cost": 12.0},
        {"date": "2026-05-16T00:00:00", "consumption": 24.0, "cost": None},
        {"date": "2026-05-17T00:00:00", "consumption": 24.0, "cost": 12.0},
    ]
    energy, cost, null_count = MercuryStatisticsImporter._build_hourly_entries(
        records, [], 0.0, 0.0, -1.0
    )
    assert null_count == 2
    assert len(energy) == 24
    assert len(cost) == 24


def test_hourly_split_counts_unparseable_date() -> None:
    """Records with malformed `date` fields are counted as null skips, not raised."""
    records = [
        {"date": "not-a-date", "consumption": 24.0, "cost": 12.0},
        {"date": None, "consumption": 24.0, "cost": 12.0},
    ]
    energy, _cost, null_count = MercuryStatisticsImporter._build_hourly_entries(
        records, [], 0.0, 0.0, -1.0
    )
    assert null_count == 2
    assert len(energy) == 0


def test_hourly_records_emit_one_entry_each() -> None:
    """One hourly record produces exactly one StatisticData entry (no /24 division)."""
    hourly = [
        {"datetime": "2026-04-25T00:00:00+12:00", "consumption": 0.5, "cost": 0.10},
        {"datetime": "2026-04-25T01:00:00+12:00", "consumption": 0.7, "cost": 0.14},
        {"datetime": "2026-04-25T02:00:00+12:00", "consumption": 0.3, "cost": 0.06},
    ]
    energy, cost, null = MercuryStatisticsImporter._build_hourly_entries(
        [], hourly, 0.0, 0.0, -1.0,
    )
    assert len(energy) == 3
    assert len(cost) == 3
    assert null == 0
    # 2026-04-25 00:00 NZ (NZST = UTC+12) -> 2026-04-24 12:00 UTC.
    assert energy[0]["start"] == datetime(2026, 4, 24, 12, 0, tzinfo=timezone.utc)
    assert energy[0]["state"] == pytest.approx(0.5)
    assert cost[0]["state"] == pytest.approx(0.10)
    # Cumulative sums follow raw values — no division applied.
    assert energy[2]["sum"] == pytest.approx(1.5)
    assert cost[2]["sum"] == pytest.approx(0.30)


def test_hourly_day_is_completed_from_daily_total() -> None:
    """Hourly readings win, and the daily total fills the hours that are missing."""
    daily = [
        {"date": "2026-04-25T00:00:00", "consumption": 24.0, "cost": 12.0},
        {"date": "2026-04-26T00:00:00", "consumption": 12.0, "cost": 6.0},
    ]
    hourly = [
        {"datetime": "2026-04-25T10:00:00+12:00", "consumption": 5.0, "cost": 2.5},
    ]
    energy, cost, null = MercuryStatisticsImporter._build_hourly_entries(
        daily, hourly, 0.0, 0.0, -1.0,
    )
    assert null == 0
    assert len(energy) == 48
    assert energy[10]["state"] == pytest.approx(5.0)
    assert energy[23]["sum"] == pytest.approx(24.0)
    assert cost[23]["sum"] == pytest.approx(12.0)
    assert energy[-1]["sum"] == pytest.approx(36.0)
    assert cost[-1]["sum"] == pytest.approx(18.0)


def _hours(day: datetime, count: int, kwh: float, cost: float) -> list[dict]:
    start = day.astimezone(timezone.utc)
    return [
        {
            "datetime": (start + timedelta(hours=i)).astimezone(NZ).isoformat(),
            "consumption": kwh,
            "cost": cost,
        }
        for i in range(count)
    ]


@pytest.mark.parametrize(
    ("day", "count"),
    [
        (datetime(2026, 5, 15, tzinfo=NZ), 24),
        (datetime(2026, 4, 5, tzinfo=NZ), 25),
        (datetime(2026, 9, 27, tzinfo=NZ), 23),
    ],
)
def test_hourly_cost_includes_daily_fixed_charge(day, count) -> None:
    """Mercury's hourly cost leaves out the fixed charge; its daily cost includes it."""
    daily = [{"date": day.isoformat(), "consumption": count * 1.0, "cost": 10.0}]
    energy, cost, _ = MercuryStatisticsImporter._build_hourly_entries(
        daily, _hours(day, count, 1.0, 0.25), 0.0, 0.0, -1.0
    )
    assert len(cost) == count
    assert energy[-1]["sum"] == pytest.approx(count)
    assert cost[-1]["sum"] == pytest.approx(10.0)


def test_free_power_day_uses_daily_cost() -> None:
    """A daily cost below the hourly sum wins, without negative hours."""
    day = datetime(2026, 5, 15, tzinfo=NZ)
    daily = [{"date": day.isoformat(), "consumption": 24.0, "cost": 3.0}]
    _, cost, _ = MercuryStatisticsImporter._build_hourly_entries(
        daily, _hours(day, 24, 1.0, 0.25), 0.0, 0.0, -1.0
    )
    assert cost[-1]["sum"] == pytest.approx(3.0)
    assert min(c["state"] for c in cost) >= 0


@pytest.mark.parametrize("hours, daily_total", [(24, None), (10, 10.0)])
def test_unfinished_recent_day_is_held_back(hours, daily_total) -> None:
    """Imported hours are never revised, so wait for the day's final total."""
    today = datetime.now(NZ).replace(hour=0, minute=0, second=0, microsecond=0)
    done, recent = today - timedelta(days=3), today - timedelta(days=2)
    # 23 or 25 when the finished day is a daylight saving change
    full = round((done + timedelta(days=1)).timestamp() - done.timestamp()) // 3600
    daily = [{"date": done.isoformat(), "consumption": full * 1.0, "cost": 10.0}]
    if daily_total is not None:
        daily.append({"date": recent.isoformat(), "consumption": daily_total, "cost": 6.0})
    hourly = _hours(done, full, 1.0, 0.25) + _hours(recent, hours, 1.0, 0.25)
    energy, cost, _ = MercuryStatisticsImporter._build_hourly_entries(
        daily, hourly, 0.0, 0.0, -1.0
    )
    assert energy[-1]["start"] < recent.astimezone(timezone.utc)
    assert cost[-1]["sum"] == pytest.approx(10.0)


def test_daily_only_path_unchanged_when_no_hourly() -> None:
    """Empty hourly_records preserves the original daily-split behaviour exactly."""
    daily = [{"date": "2026-05-15T00:00:00", "consumption": 24.0, "cost": 12.0}]
    energy, cost, null = MercuryStatisticsImporter._build_hourly_entries(
        daily, [], 0.0, 0.0, -1.0,
    )
    assert len(energy) == 24
    assert energy[0]["state"] == pytest.approx(1.0)
    assert cost[0]["state"] == pytest.approx(0.5)
    assert null == 0


def test_merged_sums_strictly_monotonic() -> None:
    """Cumulative sum is monotonic across mixed daily-split + hourly entries."""
    daily = [{"date": "2026-04-23T00:00:00", "consumption": 24.0, "cost": 12.0}]
    hourly = [
        {"datetime": "2026-04-25T10:00:00+12:00", "consumption": 0.5, "cost": 0.10},
        {"datetime": "2026-04-25T11:00:00+12:00", "consumption": 0.7, "cost": 0.14},
    ]
    energy, _cost, _null = MercuryStatisticsImporter._build_hourly_entries(
        daily, hourly, 0.0, 0.0, -1.0,
    )
    # Entries appear in chronological order; sums increase strictly monotonically.
    starts = [e["start"] for e in energy]
    assert starts == sorted(starts)
    sums = [e["sum"] for e in energy]
    assert all(b > a for a, b in zip(sums, sums[1:]))


# ----------------------------------------------------------------------------
# Integration smoke tests (use the `hass` fixture from
# pytest-homeassistant-custom-component)
# ----------------------------------------------------------------------------


async def test_async_update_first_run_calls_add_external_statistics(hass) -> None:
    """First run with empty recorder calls async_add_external_statistics twice."""
    importer = MercuryStatisticsImporter(hass, "test@example.com")
    await hass.async_block_till_done()

    # The recorder isn't set up in the bare hass fixture, so mock get_instance
    # to return a fake recorder whose async_add_executor_job just runs the callable.
    mock_recorder = MagicMock()

    async def _exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    mock_recorder.async_add_executor_job = _exec

    with patch(
        "custom_components.mercury_co_nz.statistics.get_instance",
        return_value=mock_recorder,
    ), patch(
        "custom_components.mercury_co_nz.statistics.get_last_statistics",
        return_value={},
    ), patch(
        "custom_components.mercury_co_nz.statistics.async_add_external_statistics"
    ) as mock_add:
        coordinator_data = {
            "bill_account_id": "ACC1",
            "extended_daily_usage_history": [
                {"date": "2026-05-15T00:00:00", "consumption": 24.0, "cost": 12.0}
            ],
        }
        await importer.async_update(coordinator_data)

    assert mock_add.call_count == 2
    metas = [call.args[1] for call in mock_add.call_args_list]
    stat_ids = sorted(m["statistic_id"] for m in metas)
    assert stat_ids == [
        f"{DOMAIN}:acc1_energy_consumption",
        f"{DOMAIN}:acc1_energy_cost",
    ]


async def test_async_update_id_flip_logs_error_and_does_not_write(hass, caplog) -> None:
    """Second run with a different prefix MUST NOT write and MUST log ERROR."""
    importer = MercuryStatisticsImporter(hass, "test@example.com")
    await hass.async_block_till_done()
    importer._id_prefix = "old_prefix"

    with patch(
        "custom_components.mercury_co_nz.statistics.async_add_external_statistics"
    ) as mock_add, caplog.at_level("ERROR"):
        coordinator_data = {
            "bill_account_id": "NEW123",
            "extended_daily_usage_history": [
                {"date": "2026-05-15T00:00:00", "consumption": 24.0, "cost": 12.0}
            ],
        }
        await importer.async_update(coordinator_data)

    mock_add.assert_not_called()
    assert any("ID changed" in rec.message for rec in caplog.records)


async def test_async_update_first_run_for_gas_emits_monthly_entries(hass) -> None:
    """Gas importer with monthly records emits 2 stats with gas-suffixed IDs."""
    importer = MercuryStatisticsImporter(hass, "test@example.com", fuel_type="gas")
    await hass.async_block_till_done()

    mock_recorder = MagicMock()

    async def _exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    mock_recorder.async_add_executor_job = _exec

    with patch(
        "custom_components.mercury_co_nz.statistics.get_instance",
        return_value=mock_recorder,
    ), patch(
        "custom_components.mercury_co_nz.statistics.get_last_statistics",
        return_value={},
    ), patch(
        "custom_components.mercury_co_nz.statistics.async_add_external_statistics"
    ) as mock_add:
        coordinator_data = {
            "bill_account_id": "ACC1",
            "gas_monthly_usage_history": [
                {
                    "date": "2026-02-01",
                    "consumption": 100.0,
                    "cost": 25.0,
                    "invoice_from": "2026-02-01T00:00:00+13:00",
                    "invoice_to": "2026-03-01T00:00:00+13:00",
                },
                {
                    "date": "2026-03-01",
                    "consumption": 80.0,
                    "cost": 20.0,
                    "invoice_from": "2026-03-01T00:00:00+13:00",
                    "invoice_to": "2026-04-01T00:00:00+13:00",
                },
            ],
        }
        await importer.async_update(coordinator_data)

    assert mock_add.call_count == 2
    metas = [call.args[1] for call in mock_add.call_args_list]
    stat_ids = sorted(m["statistic_id"] for m in metas)
    assert stat_ids == [
        f"{DOMAIN}:acc1_gas_consumption",
        f"{DOMAIN}:acc1_gas_cost",
    ]
    # Verify the entries themselves: 2 invoice periods → 2 entries each, monotonic sums
    energy_call = next(c for c in mock_add.call_args_list if "consumption" in c.args[1]["statistic_id"])
    energy_entries = energy_call.args[2]
    assert len(energy_entries) == 2
    assert [e["sum"] for e in energy_entries] == [100.0, 180.0]


async def test_async_update_recorder_unavailable_increments_failure_count(
    hass,
) -> None:
    """`get_instance` raising KeyError must increment _consecutive_failures, not raise."""
    importer = MercuryStatisticsImporter(hass, "test@example.com")
    await hass.async_block_till_done()
    importer._id_prefix = "acc1"

    with patch(
        "custom_components.mercury_co_nz.statistics.get_instance",
        side_effect=KeyError("recorder not ready"),
    ):
        coordinator_data = {
            "bill_account_id": "acc1",
            "extended_daily_usage_history": [
                {"date": "2026-05-15T00:00:00", "consumption": 24.0, "cost": 12.0}
            ],
        }
        await importer.async_update(coordinator_data)
        assert importer._consecutive_failures == 1
        await importer.async_update(coordinator_data)
        assert importer._consecutive_failures == 2


# ----------------------------------------------------------------------------
# v2.1.3 — issue #38: a failed bill call must not change the statistics ID
# ----------------------------------------------------------------------------

_DAILY = [{"date": "2026-05-15T00:00:00", "consumption": 24.0, "cost": 12.0}]


def _patched_recorder():
    mock_recorder = MagicMock()

    async def _exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    mock_recorder.async_add_executor_job = _exec
    return (
        patch(
            "custom_components.mercury_co_nz.statistics.get_instance",
            return_value=mock_recorder,
        ),
        patch(
            "custom_components.mercury_co_nz.statistics.get_last_statistics",
            return_value={},
        ),
        patch(
            "custom_components.mercury_co_nz.statistics.async_add_external_statistics"
        ),
    )


async def test_issue_38_missing_account_id_keeps_locked_prefix(hass, caplog) -> None:
    """Bill API down (no bill_account_id): keep importing under the locked ID,
    with no 'ID changed' error."""
    importer = MercuryStatisticsImporter(hass, "test@example.com")
    await hass.async_block_till_done()
    importer._id_prefix = "acc1"

    get_instance_p, last_p, add_p = _patched_recorder()
    with get_instance_p, last_p, add_p as mock_add, caplog.at_level("ERROR"):
        await importer.async_update({"extended_daily_usage_history": _DAILY})

    assert not any("ID changed" in rec.message for rec in caplog.records)
    stat_ids = sorted(c.args[1]["statistic_id"] for c in mock_add.call_args_list)
    assert stat_ids == [
        f"{DOMAIN}:acc1_energy_consumption",
        f"{DOMAIN}:acc1_energy_cost",
    ]
    assert importer._id_prefix == "acc1"


async def test_issue_38_first_run_defers_instead_of_locking_fallback(hass) -> None:
    """No lock yet and no account ID: don't pin the email-hash fallback during
    an outage. Lock the real ID once it arrives."""
    importer = MercuryStatisticsImporter(hass, "test@example.com")
    await hass.async_block_till_done()

    get_instance_p, last_p, add_p = _patched_recorder()
    with get_instance_p, last_p, add_p as mock_add:
        await importer.async_update({"extended_daily_usage_history": _DAILY})
        mock_add.assert_not_called()
        assert importer._id_prefix is None

        await importer.async_update(
            {"bill_account_id": "ACC1", "extended_daily_usage_history": _DAILY}
        )

    assert importer._id_prefix == "acc1"
    assert mock_add.call_count == 2


async def test_issue_38_falls_back_to_email_hash_after_waiting(hass) -> None:
    """An account that never reports an ID still gets statistics, under the
    email-hash fallback, once the wait is over."""
    from custom_components.mercury_co_nz.const import STATISTICS_ACCOUNT_ID_WAIT_CYCLES

    importer = MercuryStatisticsImporter(hass, "test@example.com")
    await hass.async_block_till_done()

    get_instance_p, last_p, add_p = _patched_recorder()
    with get_instance_p, last_p, add_p as mock_add:
        for _ in range(STATISTICS_ACCOUNT_ID_WAIT_CYCLES - 1):
            await importer.async_update({"extended_daily_usage_history": _DAILY})
        mock_add.assert_not_called()
        await importer.async_update({"extended_daily_usage_history": _DAILY})

    assert importer._id_prefix == f"acct_{importer._email_hash}"
    assert mock_add.call_count == 2


async def test_issue_38_persisted_prefix_loaded_before_first_update(
    hass, hass_storage
) -> None:
    """Startup race: the first update can run before the background Store load
    finishes. It must wait for the saved lock instead of overwriting it."""
    importer_key = MercuryStatisticsImporter(hass, "test@example.com")._store.key
    await hass.async_block_till_done()
    hass_storage[importer_key] = {
        "version": 1,
        "key": importer_key,
        "data": {"id_prefix": "acc1", "first_seen": "2026-01-01T00:00:00+00:00"},
    }

    importer = MercuryStatisticsImporter(hass, "test@example.com")
    # Deliberately NO async_block_till_done: update straight away, with the
    # bill call failing (no bill_account_id) as on a bad restart.
    get_instance_p, last_p, add_p = _patched_recorder()
    with get_instance_p, last_p, add_p as mock_add:
        await importer.async_update({"extended_daily_usage_history": _DAILY})

    assert importer._id_prefix == "acc1"
    stat_ids = sorted(c.args[1]["statistic_id"] for c in mock_add.call_args_list)
    assert stat_ids[0] == f"{DOMAIN}:acc1_energy_consumption"
    assert hass_storage[importer_key]["data"]["id_prefix"] == "acc1"
