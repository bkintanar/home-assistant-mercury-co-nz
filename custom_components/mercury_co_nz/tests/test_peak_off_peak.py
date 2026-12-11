"""Flex Rates (time-of-use) peak/off-peak support (#41)."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mercury_co_nz.config_flow import MercuryOptionsFlow
from custom_components.mercury_co_nz.mercury_api import MercuryAPI
from custom_components.mercury_co_nz.sensor import MercurySensor
from custom_components.mercury_co_nz.tariff import PeakSchedule, schedule_from_options

PEAK = {
    "kind": "peak_off_peak",
    "enabled": True,
    "peak_windows": "07:00-11:00, 17:00-21:30",
    "time_zone": "Pacific/Auckland",
}


def at(local):
    return datetime.fromisoformat(local)


@pytest.mark.parametrize(
    ("stamp", "expected"),
    [
        ("2026-12-14T06:59:00+13:00", "off-peak"),
        ("2026-12-14T07:00:00+13:00", "peak"),
        ("2026-12-14T10:59:00+13:00", "peak"),
        ("2026-12-14T11:00:00+13:00", "off-peak"),
        ("2026-12-14T17:00:00+13:00", "peak"),
        ("2026-12-14T21:29:00+13:00", "peak"),
        ("2026-12-14T21:30:00+13:00", "off-peak"),
        # The same wall-clock times in winter (NZST).
        ("2026-07-13T21:29:00+12:00", "peak"),
        ("2026-07-13T21:30:00+12:00", "off-peak"),
        # Given in UTC: 08:00Z is 21:00 NZDT.
        ("2026-12-14T08:00:00+00:00", "peak"),
    ],
)
def test_peak_windows_switch_on_the_half_hour(stamp, expected):
    assert schedule_from_options(PEAK).period(at(stamp)) == expected


def test_weekend_off_peak_and_end_of_day_window():
    schedule = PeakSchedule.from_options({**PEAK, "weekend_off_peak": True})
    assert schedule.period(at("2026-12-12T08:00:00+13:00")) == "off-peak"  # Saturday
    assert schedule.period(at("2026-12-14T08:00:00+13:00")) == "peak"  # Monday
    late = PeakSchedule.from_options({**PEAK, "peak_windows": "17:00-24:00"})
    assert late.period(at("2026-12-14T23:59:00+13:00")) == "peak"
    assert late.period(at("2026-12-15T00:00:00+13:00")) == "off-peak"


@pytest.mark.parametrize(
    "windows",
    [
        "",
        "peak",
        "07:15-11:00",
        "11:00-07:00",
        "07:00-07:00",
        "21:00-01:00",
        "07:00-11:00, 10:30-12:00",
        "00:00-24:00",
        "25:00-26:00",
        "07:00-24:30",
    ],
)
def test_bad_peak_windows_rejected(windows):
    with pytest.raises(ValueError):
        PeakSchedule.from_options({**PEAK, "peak_windows": windows})


def test_disabled_or_unknown_time_basis():
    assert schedule_from_options({**PEAK, "enabled": False}) is None
    assert schedule_from_options(None) is None
    with pytest.raises(ValueError):
        PeakSchedule.from_options({**PEAK, "time_zone": "Australia/Sydney"})
    # Entered out of order and without spaces: still fine.
    assert PeakSchedule.from_options({**PEAK, "peak_windows": "17:00-21:30,7:00-11:00"}).windows == (
        (420, 660), (1020, 1290))


@pytest.mark.parametrize(
    ("peak_name", "off_peak_name"),
    [("Peak", "Off-peak"), ("PEAK", "Off Peak"), ("peak", "off_peak"), ("Peak", "Offpeak")],
)
def test_peak_and_off_peak_rates_read_from_plan(peak_name, off_peak_name):
    api = MercuryAPI.__new__(MercuryAPI)
    current = {
        "isTouPlan": True,
        "charges": {
            "unitRates": [
                {"name": peak_name, "rate": "$0.3512", "measure": "per kWh"},
                {"name": off_peak_name, "rate": "$0.1834", "measure": "per kWh"},
            ],
        },
    }
    result = api._normalize_plans_data(SimpleNamespace(current_plan=current))
    assert result["peak_rate"] == 0.3512
    assert result["off_peak_rate"] == 0.1834
    assert result["day_rate"] is None and result["night_rate"] is None


def test_off_peak_is_not_mistaken_for_peak():
    api = MercuryAPI.__new__(MercuryAPI)
    current = {"charges": {"unitRates": [{"name": "Off-peak", "rate": "$0.18"}]}}
    result = api._normalize_plans_data(SimpleNamespace(current_plan=current))
    assert result["peak_rate"] is None
    assert result["off_peak_rate"] == 0.18


def test_latest_day_split_comes_from_mercury():
    """pymercury 1.1.6 keeps Mercury's per-period values on usage_data."""
    from pymercury.api.models.electricity import ElectricityUsage

    days = ["2026-11-27T00:00:00+13:00", "2026-11-28T00:00:00+13:00"]
    usage = ElectricityUsage({
        "usage": [
            {"label": "peak", "data": [
                {"date": days[0], "consumption": 6.0, "cost": 3.0},
                {"date": days[1], "consumption": 7.87, "cost": 4.12},
            ]},
            {"label": "off-peak", "data": [
                {"date": days[0], "consumption": 10.0, "cost": 3.5},
                {"date": days[1], "consumption": 13.98, "cost": 4.61},
            ]},
        ]
    })
    api = MercuryAPI.__new__(MercuryAPI)
    result = api._process_electricity_usage(usage)
    assert result["latest_daily_usage"] == pytest.approx(21.85)
    assert result["latest_daily_peak_usage"] == 7.87
    assert result["latest_daily_off_peak_usage"] == 13.98
    assert result["latest_daily_peak_cost"] == 4.12
    assert result["latest_daily_off_peak_cost"] == 4.61


def test_no_split_for_anytime_accounts_or_bad_values():
    from pymercury.api.models.electricity import ElectricityUsage

    day = "2026-11-28T00:00:00+13:00"
    usage = ElectricityUsage({
        "usage": [{"label": "actual", "data": [{"date": day, "consumption": 20.0, "cost": 6.0}]}]
    })
    api = MercuryAPI.__new__(MercuryAPI)
    assert not any("peak" in key for key in api._process_electricity_usage(usage))
    usage = SimpleNamespace(usage_data=[{"rate_periods": {
        "peak": {"consumption": float("nan"), "cost": None},
        "off-peak": {"consumption": 3.0, "cost": True},
    }}])
    assert api._latest_rate_period_split(usage) == {"latest_daily_off_peak_usage": 3.0}


def flex_sensor(kind, *, schedule=None, data=None):
    entry = MockConfigEntry(
        domain="mercury_co_nz",
        data={},
        options={"tariff_schedules": {"flex": schedule} if schedule else {}},
    )
    coordinator = MagicMock()
    coordinator.data = data if data is not None else {
        "plan_anytime_rate": None,
        "plan_peak_rate": 0.35,
        "plan_off_peak_rate": 0.18,
    }
    coordinator.last_update_success = True
    return MercurySensor(
        coordinator, kind, "Mercury", "test@example.com", entry,
        service_id="flex", is_primary=True,
    )


def test_current_rate_follows_peak_windows():
    rate = flex_sensor("plan_anytime_rate", schedule=PEAK)
    period = flex_sensor("tariff_period", schedule=PEAK)
    now = "custom_components.mercury_co_nz.sensor.dt_util.utcnow"
    with patch(now, return_value=at("2026-12-14T21:29:00+13:00")):
        assert rate.native_value == 0.35
        assert period.native_value == "peak"
    with patch(now, return_value=at("2026-12-14T21:30:00+13:00")):
        assert rate.native_value == 0.18
        assert period.native_value == "off-peak"
    assert rate.extra_state_attributes["current_rate_source"] == "user_schedule"
    assert rate.name == "Current Rate"


def test_current_rate_unknown_on_flex_without_schedule():
    rate = flex_sensor("plan_anytime_rate")
    assert rate.native_value is None
    assert rate.extra_state_attributes["current_rate_source"] == "needs_schedule"
    # An anytime plan keeps Mercury's single price, with or without a schedule.
    anytime = flex_sensor("plan_anytime_rate", data={"plan_anytime_rate": 0.29})
    assert anytime.native_value == 0.29
    assert anytime.extra_state_attributes["current_rate_source"] == "mercury_plan_price"


def test_peak_usage_sensors_unknown_not_zero_when_missing():
    sensor = flex_sensor("latest_daily_peak_usage", data={"plan_peak_rate": 0.35})
    assert sensor.native_value is None
    sensor = flex_sensor("latest_daily_peak_usage", data={"latest_daily_peak_usage": 7.87})
    assert sensor.native_value == 7.87
    assert sensor.unit_of_measurement == "kWh"


def options_flow(hass, options, data):
    entry = MockConfigEntry(domain="mercury_co_nz", data={}, options=options)
    entry.add_to_hass(hass)
    hass.data.setdefault("mercury_co_nz", {})[entry.entry_id] = SimpleNamespace(
        _all_electricity_services=[SimpleNamespace(service_id="flex", address="Home")],
        _primary_service_id="flex",
        data=data,
    )
    flow = MercuryOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id
    return flow


async def test_flex_meter_gets_peak_form_and_saves_windows(hass):
    old_day_night = {"enabled": False, "night_start": "21:00", "night_end": "07:00"}
    flow = options_flow(
        hass,
        {"tariff_schedules": {"flex": old_day_night, "other": {"enabled": False}}, "icp": None},
        {"plan_peak_rate": 0.35, "plan_off_peak_rate": 0.18},
    )
    form = await flow.async_step_tariff_meter()
    assert form["step_id"] == "tariff_peak"
    assert "peak_windows" not in form["data_schema"]({"enabled": False})
    bad = await flow.async_step_tariff_peak({"enabled": True, "peak_windows": "07:15-11:00",
                                             "weekend_off_peak": False, "time_zone": "Pacific/Auckland"})
    assert bad["errors"] == {"base": "invalid_peak_windows"}
    done = await flow.async_step_tariff_peak({"enabled": True, "peak_windows": "07:00-11:00, 17:00-21:30",
                                              "weekend_off_peak": False, "time_zone": "Pacific/Auckland"})
    saved = done["data"]["tariff_schedules"]
    assert saved["flex"] == {"kind": "peak_off_peak", "enabled": True,
                             "peak_windows": "07:00-11:00, 17:00-21:30",
                             "weekend_off_peak": False, "time_zone": "Pacific/Auckland"}
    assert saved["other"] == {"enabled": False}
    assert "icp" in done["data"]


async def test_other_plans_keep_day_night_form(hass):
    flow = options_flow(hass, {}, {"plan_day_rate": 0.27, "plan_night_rate": 0.16})
    form = await flow.async_step_tariff_meter()
    assert form["step_id"] == "tariff_network"


async def test_meter_register_failures_back_off_and_keep_last_reading():
    api = MercuryAPI.__new__(MercuryAPI)
    good = SimpleNamespace(raw_data={"meterReads": [
        {"meterNumber": "M1", "registers": [{"registerNumber": "1", "lastReading": "100"}]},
    ]})
    reads = MagicMock(side_effect=RuntimeError("503"))
    api._client = SimpleNamespace(_api_client=SimpleNamespace(get_electricity_meter_reads=reads))
    clock = "custom_components.mercury_co_nz.mercury_api.time.monotonic"
    with patch(clock, return_value=1000.0):
        assert await api._get_meter_registers("c", "a", "s") == {}
        assert await api._get_meter_registers("c", "a", "s") == {}
    assert reads.call_count == 1  # not retried on the next poll
    reads.side_effect = None
    reads.return_value = good
    with patch(clock, return_value=1000.0 + 3600):
        assert (await api._get_meter_registers("c", "a", "s"))["meter_register_count"] == 1
    reads.side_effect = RuntimeError("503")
    with patch(clock, return_value=1000.0 + 3600 + 6 * 3600):
        stale = await api._get_meter_registers("c", "a", "s")
    assert stale["meter_registers"][0]["reading"] == "100"
    assert reads.call_count == 3
