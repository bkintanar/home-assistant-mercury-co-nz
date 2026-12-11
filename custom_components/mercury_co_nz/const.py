"""Constants for the Mercury Energy NZ integration."""

import json
from pathlib import Path
from typing import Final

# Read version from manifest.json
_MANIFEST_PATH = Path(__file__).parent / "manifest.json"
with open(_MANIFEST_PATH, encoding="utf-8") as _f:
    INTEGRATION_VERSION: Final[str] = json.load(_f).get("version", "0.0.0")

DOMAIN: Final[str] = "mercury_co_nz"

# Base URL for frontend Lovelace resources (must match static path prefix)
URL_BASE: Final[str] = f"/api/{DOMAIN}"

# JavaScript modules to register as Lovelace resources (cards only; core/styles are imported by cards)
JSMODULES: Final[list[dict[str, str]]] = [
    {"name": "Mercury Energy Usage Card", "filename": "energy-usage-card.js", "version": INTEGRATION_VERSION},
    {"name": "Mercury Energy Weekly Summary Card", "filename": "energy-weekly-summary-card.js", "version": INTEGRATION_VERSION},
    {"name": "Mercury Energy Monthly Summary Card", "filename": "energy-monthly-summary-card.js", "version": INTEGRATION_VERSION},
    {"name": "Mercury Gas Monthly Summary Card", "filename": "gas-monthly-summary-card.js", "version": INTEGRATION_VERSION},
]

# Configuration keys
CONF_EMAIL = "email"
CONF_PASSWORD = "password"
# Options key (v2.1.0): pin a single electricity ICP (service_id) for this HA
# instance. Empty/absent = all ICPs (v2.0.0 behavior).
CONF_ICP = "icp"

# Default values
DEFAULT_SCAN_INTERVAL = 5  # minutes
DEFAULT_NAME = "Mercury NZ"

# Sensor types
SENSOR_TYPES = {
    "total_usage": {
        "name": "Total Usage (7 days)",
        "unit": "kWh",
        "icon": "mdi:lightning-bolt",
        "device_class": "energy",
        # state_class=total (not total_increasing): Mercury reports a windowed sum
        # over the trailing 7 days. When the window rolls forward the value can
        # decrease, which violates total_increasing's monotonic contract and
        # corrupts long-term-stat accumulators.
        "state_class": "total",
    },
    "energy_usage": {
        "name": "Energy Usage",
        "unit": "kWh",
        "icon": "mdi:flash",
        "device_class": "energy",
        "state_class": "total",
    },
    "current_bill": {
        "name": "Current Bill (7 days)",
        "unit": "$",
        "icon": "mdi:currency-usd",
        "device_class": "monetary",
        "state_class": "total",
    },
    "latest_daily_usage": {
        "name": "Latest Daily Usage",
        "unit": "kWh",
        "icon": "mdi:flash-outline",
        "device_class": "energy",
        "state_class": "total",
    },
    "latest_daily_cost": {
        "name": "Latest Daily Cost",
        "unit": "$",
        "icon": "mdi:cash",
        "device_class": "monetary",
        "state_class": "total",
    },
    "average_temperature": {
        "name": "Average Temperature",
        "unit": "°C",
        "icon": "mdi:thermometer",
        "device_class": "temperature",
        "state_class": "measurement",
    },
    "current_temperature": {
        "name": "Current Temperature",
        "unit": "°C",
        "icon": "mdi:thermometer-lines",
        "device_class": "temperature",
        "state_class": "measurement",
    },
    "customer_id": {
        "name": "Customer ID",
        "unit": None,
        "icon": "mdi:account-circle",
        "device_class": None,
        "state_class": None,
    },
    "hourly_usage": {
        "name": "Hourly Usage (7 days)",
        "unit": "kWh",
        "icon": "mdi:clock-outline",
        "device_class": "energy",
        # state_class=total — windowed sum over trailing 7 days, see total_usage above.
        "state_class": "total",
    },
    "monthly_usage": {
        "name": "Monthly Usage (2 months)",
        "unit": "kWh",
        "icon": "mdi:calendar-month",
        "device_class": "energy",
        # state_class=total — windowed sum over trailing 2 months, see total_usage above.
        "state_class": "total",
    },
    # Bill Summary Sensors
    "bill_account_id": {
        "name": "Account Number",
        "unit": None,
        "icon": "mdi:account-details",
        "device_class": None,
        "state_class": None,
    },
    "bill_balance": {
        "name": "Current Balance",
        "unit": "$",
        "icon": "mdi:currency-usd",
        "device_class": "monetary",
        "state_class": "total",
    },
    "bill_due_amount": {
        "name": "Amount Due",
        "unit": "$",
        "icon": "mdi:currency-usd-off",
        "device_class": "monetary",
        "state_class": "total",
    },
    "bill_bill_date": {
        "name": "Bill Date",
        "unit": None,
        "icon": "mdi:calendar-check",
        "device_class": "date",
        "state_class": None,
    },
    "bill_due_date": {
        "name": "Due Date",
        "unit": None,
        "icon": "mdi:calendar-alert",
        "device_class": "date",
        "state_class": None,
    },
    "bill_overdue_amount": {
        "name": "Overdue Amount",
        "unit": "$",
        "icon": "mdi:alert-circle",
        "device_class": "monetary",
        "state_class": "total",
    },
    "bill_statement_total": {
        "name": "Bill Total",
        "unit": "$",
        "icon": "mdi:receipt",
        "device_class": "monetary",
        "state_class": "total",
    },
    "bill_electricity_amount": {
        "name": "Electricity Amount",
        "unit": "$",
        "icon": "mdi:lightning-bolt",
        "device_class": "monetary",
        "state_class": "total",
    },
    "bill_gas_amount": {
        "name": "Gas Amount",
        "unit": "$",
        "icon": "mdi:fire",
        "device_class": "monetary",
        "state_class": "total",
    },
    "gas_monthly_usage": {
        "name": "Gas Monthly Usage",
        "unit": "kWh",
        "icon": "mdi:fire",
        "device_class": "energy",
        # Same windowed-sum reasoning as electricity total_usage — Mercury
        # reports a rolling year-to-date gas total that can roll forward,
        # so total_increasing would corrupt long-term-stat accumulators.
        "state_class": "total",
    },
    "bill_broadband_amount": {
        "name": "Broadband Amount",
        "unit": "$",
        "icon": "mdi:wifi",
        "device_class": "monetary",
        "state_class": "total",
    },
    "bill_payment_type": {
        "name": "Payment Type",
        "unit": None,
        "icon": "mdi:credit-card",
        "device_class": None,
        "state_class": None,
    },
    "bill_payment_method": {
        "name": "Payment Method",
        "unit": None,
        "icon": "mdi:bank",
        "device_class": None,
        "state_class": None,
    },
    # Weekly Summary Sensors
    "weekly_start_date": {
        "name": "Weekly Period Start",
        "unit": None,
        "icon": "mdi:calendar-week-begin",
        "device_class": "date",
        "state_class": None,
    },
    "weekly_end_date": {
        "name": "Weekly Period End",
        "unit": None,
        "icon": "mdi:calendar-week",
        "device_class": "date",
        "state_class": None,
    },
    "weekly_usage_cost": {
        "name": "Weekly Usage Cost",
        "unit": "$",
        "icon": "mdi:currency-usd",
        "device_class": "monetary",
        "state_class": "total",
    },
    "weekly_notes": {
        "name": "Weekly Usage Notes Count",
        "unit": "notes",
        "icon": "mdi:note-text",
        "device_class": None,
        "state_class": "measurement",
    },
    "weekly_usage_history": {
        "name": "Weekly Usage Days Count",
        "unit": "days",
        "icon": "mdi:chart-line",
        "device_class": None,
        "state_class": "measurement",
    },
    # Monthly Summary Sensors
    "monthly_billing_start_date": {
        "name": "Billing Period Start",
        "unit": None,
        "icon": "mdi:calendar-start",
        "device_class": "date",
        "state_class": None,
    },
    "monthly_billing_end_date": {
        "name": "Billing Period End",
        "unit": None,
        "icon": "mdi:calendar-end",
        "device_class": "date",
        "state_class": None,
    },
    "monthly_days_remaining": {
        "name": "Days Remaining in Period",
        "unit": "days",
        "icon": "mdi:calendar-clock",
        "device_class": None,
        "state_class": "measurement",
    },
    "monthly_usage_cost": {
        "name": "Current Period Cost",
        "unit": "$",
        "icon": "mdi:currency-usd",
        "device_class": "monetary",
        "state_class": "total",
    },
    "monthly_usage_consumption": {
        "name": "Current Period Usage",
        "unit": "kWh",
        "icon": "mdi:lightning-bolt",
        "device_class": "energy",
        "state_class": "total",
    },
    "monthly_billing_progress_percent": {
        "name": "Billing Period Progress",
        "unit": "%",
        "icon": "mdi:progress-clock",
        "device_class": None,
        "state_class": "measurement",
    },
    "monthly_projected_bill_note": {
        "name": "Projected Bill Note",
        "unit": None,
        "icon": "mdi:note-text",
        "device_class": None,
        "state_class": None,
    },
    # Electricity plan / current rate (issue #6) — feeds HACS dynamic_energy_cost
    # device_class deliberately None: HA's monetary class only allows state_class=total,
    # but a current rate is semantically a measurement. Tibber's price sensor follows
    # the same pattern. The unit "NZD/kWh" is the form dynamic_energy_cost parses
    # correctly (it extracts only the /kWh denominator).
    "plan_anytime_rate": {
        "name": "Current Rate",
        "unit": "NZD/kWh",
        "icon": "mdi:cash-multiple",
        "device_class": None,
        "state_class": "measurement",
    },
    "plan_daily_fixed_charge": {
        "name": "Daily Fixed Charge",
        "unit": "NZD/day",
        "icon": "mdi:cash-clock",
        "device_class": None,
        "state_class": "measurement",
    },
    "plan_current_plan_name": {
        "name": "Current Plan",
        "unit": None,
        "icon": "mdi:format-list-bulleted-type",
        "device_class": None,
        "state_class": None,
    },
    "plan_icp_number": {
        "name": "ICP Number",
        "unit": None,
        "icon": "mdi:identifier",
        "device_class": None,
        "state_class": None,
    },
    "plan_is_pending_plan_change": {
        "name": "Plan Change Pending",
        "unit": None,
        "icon": "mdi:swap-horizontal",
        "device_class": None,
        "state_class": None,
    },
}

# API Constants
DECIMAL_PLACES = 2
TEMP_DECIMAL_PLACES = 1
FALLBACK_ZERO = 0
FALLBACK_EMPTY_LIST = []

# Statistics (Energy Dashboard integration)
STATISTICS_ENERGY_SUFFIX: Final[str] = "energy_consumption"
STATISTICS_COST_SUFFIX: Final[str] = "energy_cost"
# Gas suffixes (v1.4.0). Mercury's gas API only returns monthly aggregates;
# we emit one StatisticData per invoice period.
STATISTICS_GAS_CONSUMPTION_SUFFIX: Final[str] = "gas_consumption"
STATISTICS_GAS_COST_SUFFIX: Final[str] = "gas_cost"

# Multi-ICP scope split (v2.0.0).
# ICP-scoped: per-meter values from get_usage_data() / get_electricity_plans().
# Multiplied per ICP in sensor.py — primary ICP keeps legacy entity_id,
# secondary ICPs get ICP-token-prefixed entity_ids.
# Account-scoped (everything NOT in this set): bill_*, weekly_*, monthly_*,
# customer_id — single instance attached to the parent "Mercury Account" device.
ICP_SCOPED_SENSOR_TYPES: Final[frozenset[str]] = frozenset({
    "total_usage",
    "energy_usage",
    "current_bill",
    "latest_daily_usage",
    "latest_daily_cost",
    "average_temperature",
    "current_temperature",
    "hourly_usage",
    "monthly_usage",
    "plan_anytime_rate",
    "plan_daily_fixed_charge",
    "plan_current_plan_name",
    "plan_icp_number",
    "plan_is_pending_plan_change",
})

# Tariff and source diagnostics: missing data stays unknown, never zero.
TARIFF_SENSOR_TYPES = {
    "plan_day_rate": {
        "name": "Day Rate",
        "unit": "NZD/kWh",
        "state_class": "measurement",
        "icon": "mdi:white-balance-sunny",
    },
    "plan_night_rate": {
        "name": "Night Rate",
        "unit": "NZD/kWh",
        "state_class": "measurement",
        "icon": "mdi:weather-night",
    },
    # Flex Rates (time-of-use) plans (#41).
    "plan_peak_rate": {
        "name": "Peak Rate",
        "unit": "NZD/kWh",
        "state_class": "measurement",
        "icon": "mdi:arrow-up-bold-circle-outline",
    },
    "plan_off_peak_rate": {
        "name": "Off-Peak Rate",
        "unit": "NZD/kWh",
        "state_class": "measurement",
        "icon": "mdi:arrow-down-bold-circle-outline",
    },
    # Mercury's own billed peak/off-peak split of the latest day (#41).
    "latest_daily_peak_usage": {
        "name": "Latest Daily Peak Usage",
        "unit": "kWh",
        "icon": "mdi:flash",
        "device_class": "energy",
        "state_class": "total",
    },
    "latest_daily_off_peak_usage": {
        "name": "Latest Daily Off-Peak Usage",
        "unit": "kWh",
        "icon": "mdi:flash-outline",
        "device_class": "energy",
        "state_class": "total",
    },
    "latest_daily_peak_cost": {
        "name": "Latest Daily Peak Cost",
        "unit": "$",
        "icon": "mdi:cash",
        "device_class": "monetary",
        "state_class": "total",
    },
    "latest_daily_off_peak_cost": {
        "name": "Latest Daily Off-Peak Cost",
        "unit": "$",
        "icon": "mdi:cash",
        "device_class": "monetary",
        "state_class": "total",
    },
    "tariff_period": {
        "name": "Tariff Period",
        "unit": None,
        "icon": "mdi:clock-outline",
    },
    "usage_latest_reading": {
        "entity_category": "diagnostic",
        "name": "Latest Reading Time",
        "unit": None,
        "icon": "mdi:calendar-clock",
        "device_class": "timestamp",
    },
    "usage_read_type": {
        "entity_category": "diagnostic",
        "name": "Latest Reading Type",
        "unit": None,
        "icon": "mdi:check-decagram",
    },
    "meter_register_count": {
        "entity_category": "diagnostic",
        "name": "Meter Registers",
        "unit": None,
        "icon": "mdi:counter",
    },
}
SENSOR_TYPES.update(TARIFF_SENSOR_TYPES)
ICP_SCOPED_SENSOR_TYPES = frozenset(ICP_SCOPED_SENSOR_TYPES | TARIFF_SENSOR_TYPES.keys())

# Plan-dependent sensors: created only for meters whose plan has these rates,
# so other accounts don't get permanently-unknown entities (same idea as the
# gas gate below). If plan data was unavailable at setup they are created
# anyway rather than silently dropped.
DAY_NIGHT_SENSOR_TYPES: Final[frozenset[str]] = frozenset({
    "plan_day_rate",
    "plan_night_rate",
})
PEAK_OFF_PEAK_SENSOR_TYPES: Final[frozenset[str]] = frozenset({
    "plan_peak_rate",
    "plan_off_peak_rate",
    "latest_daily_peak_usage",
    "latest_daily_off_peak_usage",
    "latest_daily_peak_cost",
    "latest_daily_off_peak_cost",
})
# Only meaningful once the user has enabled a tariff schedule for the meter.
SCHEDULE_SENSOR_TYPES: Final[frozenset[str]] = frozenset({"tariff_period"})

# Gas-only sensor types (v2.1.1, #27). Skipped entirely for accounts with no gas
# service — electricity-only customers were getting two permanently-0 entities.
# Declarative set rather than a `gas_` string match: bill_gas_amount doesn't
# carry the prefix, and the gas data/statistics gates are already explicit.
GAS_SENSOR_TYPES: Final[frozenset[str]] = frozenset({
    "gas_monthly_usage",
    "bill_gas_amount",
})
NZ_TIMEZONE: Final[str] = "Pacific/Auckland"
STATISTICS_BACKFILL_DAYS: Final[int] = 180  # matches the daily JSON retention cap
STATISTICS_HOURLY_RETENTION_DAYS: Final[int] = 180  # hourly cache retention; matches daily cap so Energy Dashboard hourly profile spans the same window
STATISTICS_FAILURE_NOTIFICATION_THRESHOLD: Final[int] = 3  # consecutive failures before user-visible notification
STATISTICS_FAILURE_BACKOFF_THRESHOLD: Final[int] = 12  # consecutive failures (≈1 hour) before stopping retries
# Issue #38: on a first run with no locked statistics ID, wait this many
# cycles (≈1 hour) for Mercury's account ID before falling back to the
# email-hash ID. A short outage must not pin the fallback permanently.
STATISTICS_ACCOUNT_ID_WAIT_CYCLES: Final[int] = 12

# Chart attribute size limits (issue #4)
# HA recorder caps state_attributes at 16384 bytes; oversize attrs are DROPPED
# (not truncated), causing unit_of_measurement to be lost and downstream
# statistics-compile to fail unit-mismatch checks. We truncate the chart-history
# attributes in extra_state_attributes to stay comfortably under 14KB total.
#
# Full 180-day history is still retained in coordinator.data + the JSON files
# at www/mercury_daily.json — used by the statistics importer (Energy Dashboard
# gets 180-day backfill) and accessible via /local/ if a future card refactor
# wants to restore the full chart range without growing entity attributes.
CHART_ATTRIBUTE_DAILY_DAYS: Final[int] = 45
CHART_ATTRIBUTE_HOURLY_HOURS: Final[int] = 48
