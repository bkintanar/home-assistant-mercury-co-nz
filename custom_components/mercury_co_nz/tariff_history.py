"""Per-meter hourly readings and calculated day/night statistics (opt-in)."""

import asyncio
import hashlib
from datetime import datetime, timedelta
import logging

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
)
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.core import CoreState
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import STATISTICS_HOURLY_RETENTION_DAYS
from .tariff import (
    Schedule,
    UTC,
    build_breakdown,
    normalize_hours,
    prune_hours,
    schedule_from_options,
)

LOGGER = logging.getLogger(__name__)
_PERIODS = ("day", "night")


def _latest_reading(hours):
    """Latest hour's time and read quality (actual/estimated), or Nones."""
    if not hours:
        return None, None
    last = max(hours, key=int)
    row = hours[last]
    read_type = row.get("read_type") or (
        "estimated"
        if row.get("is_estimated") is True
        else "actual"
        if row.get("is_estimated") is False
        else None
    )
    return datetime.fromtimestamp(int(last), UTC), read_type


def _retention_cutoff():
    """Epoch seconds before which hours are no longer kept."""
    retention = timedelta(days=STATISTICS_HOURLY_RETENTION_DAYS)
    return int((dt_util.utcnow() - retention).timestamp())


class TariffHistory:
    """Readings and calculated statistics for one meter.

    Readings are stored only while the meter has an enabled day/night
    schedule (nothing else uses them), and only for the last
    STATISTICS_HOURLY_RETENTION_DAYS. Peak/off-peak schedules store nothing:
    Mercury reports that split itself.
    """

    def __init__(self, hass, entry_id, service_id):
        self.hass = hass
        self.service_id = service_id
        # Entry and meter scoped; contains only readings, no credentials.
        self.store = Store(hass, 1, f"mercury_co_nz_tariff_{entry_id}_{service_id}")
        self.saved = None
        self.lock = asyncio.Lock()

    def _statistic_ids(self, schedule):
        identity = hashlib.sha256(self.store.key.encode()).hexdigest()[:16]
        return {
            period: f"mercury_co_nz:tariff_{identity}_{schedule.key}_{period}"
            for period in _PERIODS
        }

    async def _async_last_start(self, statistic_id):
        """Start (epoch seconds) of the newest row the recorder holds, or None."""
        last = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics, self.hass, 1, statistic_id, True, {"sum"}
        )
        entries = last.get(statistic_id, []) if last else []
        if not entries or entries[0].get("start") is None:
            return None
        start = entries[0]["start"]
        return int(start.timestamp() if isinstance(start, datetime) else start)

    async def async_update(self, records, options):
        async with self.lock:
            # Up to 180 days of hours: parse them off the event loop.
            incoming = await self.hass.async_add_executor_job(normalize_hours, records)
            latest, read_type = _latest_reading(incoming)
            result = {
                "tariff_usage_details": {"classification": "user_configured_schedule"},
                "usage_latest_reading": latest,
                "usage_read_type": read_type,
            }
            try:
                schedule = schedule_from_options(options)
            except (KeyError, ValueError, TypeError):
                LOGGER.error(
                    "Invalid tariff schedule for service %s; leaving split unknown",
                    self.service_id,
                )
                return result
            if not isinstance(schedule, Schedule):
                return result

            if self.saved is None:
                self.saved = await self.store.async_load() or {}
            hours = self.saved.setdefault("hours", {})
            cutoff = _retention_cutoff()
            # Older chart caches omit quality flags; do not erase a previously
            # retained provider flag merely by replaying one of those copies.
            changed = []
            for epoch, row in incoming.items():
                if int(epoch) < cutoff:
                    continue  # already folded into the series base, if ever stored
                for key in ("is_estimated", "read_type"):
                    if row[key] is None and epoch in hours:
                        row[key] = hours[epoch].get(key)
                if hours.get(epoch) != row:
                    hours[epoch] = row
                    changed.append(int(epoch))

            # One running series per schedule. A changed schedule gets new
            # statistic IDs and starts again from the hours still stored.
            series_state = self.saved.get("series")
            if not series_state or series_state.get("key") != schedule.key:
                series_state = self.saved["series"] = {"key": schedule.key, "base": {}}
                changed = [int(epoch) for epoch in hours]
            pruned = prune_hours(hours, schedule, cutoff, series_state["base"])
            if changed or pruned:
                await self.store.async_save(self.saved)

            ids = self._statistic_ids(schedule)
            result["tariff_usage_details"].update(
                {"schedule": options, "hours_retained": len(hours), "statistic_ids": ids}
            )
            # Never wait for recorder startup from first coordinator refresh;
            # the next regular refresh imports once HA is running.
            if not hours or self.hass.state is not CoreState.running:
                return result

            # Import from the earliest changed hour, or from wherever the
            # recorder's copy ends (first import, or rows lost in a restart).
            start = min(changed) if changed else None
            last = await self._async_last_start(ids["day"])
            newest = max(int(epoch) for epoch in hours)
            if last is None:
                start = min(int(epoch) for epoch in hours)
            elif newest > last:
                start = min(start, last + 3600) if start is not None else last + 3600
            if start is None:
                return result

            series = await self.hass.async_add_executor_job(
                build_breakdown, dict(hours), schedule, start, series_state["base"]
            )
            for period, rows in series.items():
                if not rows:
                    continue
                meta = {
                    "statistic_id": ids[period],
                    "source": "mercury_co_nz",
                    "name": f"Mercury {self.service_id} — {period} usage (calculated, {schedule.key})",
                    "unit_of_measurement": "kWh",
                    "mean_type": StatisticMeanType.NONE,
                    "unit_class": "energy",
                    "has_sum": True,
                }
                async_add_external_statistics(self.hass, meta, rows)
            return result
