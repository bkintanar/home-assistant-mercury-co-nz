"""Explicit, per-meter tariff schedules (day/night, peak/off-peak); never infer billing hours."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import math
import re
from zoneinfo import ZoneInfo

CONF_TARIFF_SCHEDULES = "tariff_schedules"
UTC = timezone.utc

# A meter's saved schedule is one of two kinds. Day/night (no "kind" key, as
# saved by the original day/night feature) also classifies hourly usage into
# calculated statistics. Peak/off-peak (Flex Rates, #41) only drives the
# current-rate and period sensors: Mercury already reports its own billed
# peak/off-peak split of usage, so nothing is classified locally.
KIND_DAY_NIGHT = "day_night"
KIND_PEAK_OFF_PEAK = "peak_off_peak"
SUPPORTED_TIME_ZONES = ("Pacific/Auckland", "Etc/GMT-12")

# Rate sensor that holds the price for each period name a schedule returns.
PERIOD_RATE_KEYS = {
    "day": "plan_day_rate",
    "night": "plan_night_rate",
    "peak": "plan_peak_rate",
    "off-peak": "plan_off_peak_rate",
}


@dataclass(frozen=True)
class Schedule:
    night_start: int
    night_end: int
    start_date: date
    time_zone: str = "Pacific/Auckland"
    weekend_night: bool = False

    @classmethod
    def from_options(cls, options):
        if not options or not options.get("enabled"):
            return None

        # Source samples cover whole hours. A half-hour boundary cannot be
        # split accurately, so reject it rather than prorating consumption.
        def hour(value):
            if not isinstance(value, str) or len(value) != 5 or value[2:] != ":00":
                raise ValueError("Use whole-hour boundaries")
            result = int(value[:2])
            if not 0 <= result <= 23:
                raise ValueError("Invalid hour")
            return result

        start, end = hour(options["night_start"]), hour(options["night_end"])
        if start == end:
            raise ValueError("Day and night must both have nonzero duration")
        zone = options.get("time_zone", "Pacific/Auckland")
        if zone not in SUPPORTED_TIME_ZONES:
            raise ValueError("Unsupported time basis")
        weekend = options.get("weekend_night", False)
        if not isinstance(weekend, bool):
            raise ValueError("Invalid weekend option")
        return cls(start, end, date.fromisoformat(options["start_date"]), zone, weekend)

    @property
    def key(self):
        # A changed schedule gets a separate series; never silently reinterpret
        # old statistics or leave stale bins from the old schedule in a new one.
        value = (
            f"{self.night_start}:{self.night_end}:{self.start_date}:{self.time_zone}"
        )
        # Preserve IDs for all existing daily schedules.
        if self.weekend_night:
            value += ":weekend_night"
        return hashlib.sha256(value.encode()).hexdigest()[:12]

    def period(self, stamp):
        local = stamp.astimezone(ZoneInfo(self.time_zone))
        if local.date() < self.start_date:
            return None
        if self.weekend_night and local.weekday() >= 5:
            return "night"
        h = local.hour
        night = (
            self.night_start <= h < self.night_end
            if self.night_start < self.night_end
            else h >= self.night_start or h < self.night_end
        )
        return "night" if night else "day"


_WINDOW = re.compile(r"^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$")


def _window_minutes(hour, minute):
    hour, minute = int(hour), int(minute)
    # NZ retail periods change on the half hour; nothing finer is billed.
    if minute not in (0, 30) or not 0 <= hour <= 24 or (hour == 24 and minute):
        raise ValueError("Use times on the hour or half hour, 00:00 to 24:00")
    return hour * 60 + minute


@dataclass(frozen=True)
class PeakSchedule:
    """User-entered peak windows (Flex Rates); every other time is off-peak.

    Windows are local times like "07:00-11:00, 17:00-21:30". A window can't
    cross midnight: enter it as two windows. No billing hours are assumed.
    """

    windows: tuple
    weekend_off_peak: bool = False
    time_zone: str = "Pacific/Auckland"

    @classmethod
    def from_options(cls, options):
        if not options or not options.get("enabled"):
            return None
        raw = options.get("peak_windows")
        if not isinstance(raw, str) or not raw.strip():
            raise ValueError("Enter at least one peak window")
        windows = []
        for part in raw.split(","):
            match = _WINDOW.match(part.strip())
            if not match:
                raise ValueError(f"Can't read peak window {part.strip()!r}")
            start = _window_minutes(match[1], match[2])
            end = _window_minutes(match[3], match[4])
            if start >= end:
                raise ValueError("Each peak window must end after it starts")
            windows.append((start, end))
        windows.sort()
        for (_, previous_end), (start, _) in zip(windows, windows[1:]):
            if start < previous_end:
                raise ValueError("Peak windows overlap")
        if sum(end - start for start, end in windows) >= 24 * 60:
            raise ValueError("Off-peak must cover some of the day")
        zone = options.get("time_zone", "Pacific/Auckland")
        if zone not in SUPPORTED_TIME_ZONES:
            raise ValueError("Unsupported time basis")
        weekend = options.get("weekend_off_peak", False)
        if not isinstance(weekend, bool):
            raise ValueError("Invalid weekend option")
        return cls(tuple(windows), weekend, zone)

    def period(self, stamp):
        local = stamp.astimezone(ZoneInfo(self.time_zone))
        if self.weekend_off_peak and local.weekday() >= 5:
            return "off-peak"
        minute = local.hour * 60 + local.minute
        peak = any(start <= minute < end for start, end in self.windows)
        return "peak" if peak else "off-peak"


def schedule_from_options(options):
    """The meter's enabled schedule (either kind), or None if not enabled.

    Raises ValueError/KeyError/TypeError for an invalid saved schedule.
    """
    if options and options.get("kind") == KIND_PEAK_OFF_PEAK:
        return PeakSchedule.from_options(options)
    return Schedule.from_options(options)


def normalize_hours(records):
    """Validate actual hourly samples, preserving gaps and both autumn folds."""
    hours = {}
    for row in records:
        try:
            stamp = datetime.fromisoformat(
                (row.get("datetime") or row["date"]).replace("Z", "+00:00")
            )
            quantity = row.get("consumption", row.get("usage"))
            if (
                stamp.tzinfo is None
                or stamp.minute
                or stamp.second
                or stamp.microsecond
                or isinstance(quantity, bool)
                or not isinstance(quantity, (int, float))
                or not math.isfinite(quantity)
                or quantity < 0
            ):
                continue
            # Mercury sometimes emits a fictional 02:00+12:00 at spring DST.
            # Reject that placeholder without overwriting the real 03:00+13:00.
            if stamp.utcoffset() in (timedelta(hours=12), timedelta(hours=13)):
                if stamp.astimezone(ZoneInfo("Pacific/Auckland")).replace(
                    tzinfo=None
                ) != stamp.replace(tzinfo=None):
                    continue
            hours[str(int(stamp.timestamp()))] = {
                "consumption": quantity,
                "is_estimated": row.get("is_estimated"),
                "read_type": row.get("read_type"),
            }
        except (KeyError, TypeError, ValueError):
            continue
    return hours


def build_breakdown(hours, schedule, start_epoch=None, base=None):
    """Return cumulative day/night series from recorded hours.

    Rows are emitted only for hours at or after ``start_epoch`` (all hours
    when None), so a correction re-imports from the changed hour onwards
    instead of the whole history. Sums still count every earlier hour, plus
    ``base``: the per-period total of hours already trimmed from storage
    (see ``prune_hours``), which keeps the series continuous.
    """
    series = {"day": [], "night": []}
    totals = {name: Decimal(str((base or {}).get(name, 0))) for name in series}
    for epoch, value in sorted(hours.items(), key=lambda item: int(item[0])):
        stamp = datetime.fromtimestamp(int(epoch), UTC)
        period = schedule.period(stamp)
        if period is None:
            continue
        totals[period] += Decimal(str(value["consumption"]))
        if start_epoch is not None and int(epoch) < start_epoch:
            continue
        for name in series:
            series[name].append(
                {
                    "start": stamp,
                    "state": float(totals[name]),
                    "sum": float(totals[name]),
                }
            )
    return series


def prune_hours(hours, schedule, cutoff_epoch, base):
    """Drop stored hours older than ``cutoff_epoch``, folding each one's
    consumption into ``base`` (per period, as a decimal string) so later sums
    don't change. Mutates both; returns how many hours were dropped."""
    old = [epoch for epoch in hours if int(epoch) < cutoff_epoch]
    for epoch in old:
        value = hours.pop(epoch)
        period = schedule.period(datetime.fromtimestamp(int(epoch), UTC))
        if period is not None:
            total = Decimal(str(base.get(period, "0")))
            base[period] = str(total + Decimal(str(value["consumption"])))
    return len(old)
