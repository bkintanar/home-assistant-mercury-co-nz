"""Config flow for Mercury Energy NZ integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN, CONF_EMAIL, CONF_ICP
from .mercury_api import MercuryAPI
from .network_tariffs import MANUAL, NETWORK_TARIFFS, REVIEWED
from .statistics import _sanitize_for_key
from .tariff import CONF_TARIFF_SCHEDULES, KIND_PEAK_OFF_PEAK, PeakSchedule, Schedule

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): str,
    }
)


class MercuryConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Mercury Energy NZ."""

    VERSION = 1
    # MINOR_VERSION 2 (v2.0.0): added _primary_service_id to entry.data (additive,
    # backward-compatible — v1.5.x ignores the new field). Bumping minor (not major)
    # keeps HA downgrades from failing setup. See HA blog 2023-12-18 minor-version.
    MINOR_VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> "MercuryOptionsFlow":
        """Return the options flow (pin a single ICP for this instance)."""
        return MercuryOptionsFlow()

    async def _validate_mercury(self, email: str, password: str) -> bool:
        """Validate credentials with Mercury API."""
        session = async_get_clientsession(self.hass)
        api = MercuryAPI(session, email, password)
        return await api.authenticate()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                ok = await self._validate_mercury(
                    user_input[CONF_EMAIL], user_input[CONF_PASSWORD]
                )
                if not ok:
                    errors["base"] = "cannot_connect"
            except Exception as exc:  # pylint: disable=broad-except
                _LOGGER.error("Unable to connect to Mercury Energy: %s", exc)
                errors["base"] = "cannot_connect"
            else:
                if not errors:
                    await self.async_set_unique_id(user_input[CONF_EMAIL])
                    # If already configured, offer to update password in-flow instead of aborting
                    existing = next(
                        (
                            e
                            for e in self.hass.config_entries.async_entries(DOMAIN)
                            if e.unique_id == user_input[CONF_EMAIL]
                        ),
                        None,
                    )
                    if existing:
                        self.context["entry_id"] = existing.entry_id
                        self.context["email"] = user_input[CONF_EMAIL]
                        return self.async_show_form(
                            step_id="already_configured_update",
                            data_schema=vol.Schema(
                                {
                                    vol.Required(
                                        CONF_EMAIL, default=user_input[CONF_EMAIL]
                                    ): str,
                                    vol.Required(CONF_PASSWORD): str,
                                }
                            ),
                            description_placeholders={
                                "email": user_input[CONF_EMAIL],
                            },
                        )
                    return self.async_create_entry(
                        title=f"Mercury NZ - {user_input[CONF_EMAIL]}",
                        data=user_input,
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_already_configured_update(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Update password for an existing Mercury entry (shown when add finds same email)."""
        entry_id = self.context.get("entry_id")
        entry = (
            self.hass.config_entries.async_get_entry(entry_id) if entry_id else None
        )
        if not entry:
            return self.async_abort(reason="reconfigure_failed")

        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                ok = await self._validate_mercury(
                    user_input[CONF_EMAIL], user_input[CONF_PASSWORD]
                )
                if not ok:
                    errors["base"] = "cannot_connect"
            except Exception as exc:  # pylint: disable=broad-except
                _LOGGER.error("Unable to connect to Mercury Energy: %s", exc)
                errors["base"] = "cannot_connect"

            if not errors:
                # Remove the old entry and create a new one so HA runs setup from scratch.
                # This fixes entries that were never loaded or were in a failed state (no sensors).
                old_entry_id = entry.entry_id
                title = f"Mercury NZ - {user_input[CONF_EMAIL]}"
                await self.hass.config_entries.async_remove(old_entry_id)
                _LOGGER.info(
                    "Mercury: removed old entry %s; creating fresh entry so setup runs.",
                    old_entry_id,
                )
                return self.async_create_entry(title=title, data=user_input)

        return self.async_show_form(
            step_id="already_configured_update",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_EMAIL, default=entry.data.get(CONF_EMAIL)
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            description_placeholders={"email": entry.data.get(CONF_EMAIL, "")},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Reconfigure existing Mercury entry (e.g. update password)."""
        # Get entry: _get_reconfigure_entry() exists in HA 2024.10+
        if hasattr(self, "_get_reconfigure_entry"):
            entry = self._get_reconfigure_entry()
        else:
            entry_id = self.context.get("entry_id")
            entry = self.hass.config_entries.async_get_entry(entry_id) if entry_id else None

        if not entry:
            return self.async_abort(reason="reconfigure_failed")

        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                ok = await self._validate_mercury(
                    user_input[CONF_EMAIL], user_input[CONF_PASSWORD]
                )
                if not ok:
                    errors["base"] = "cannot_connect"
            except Exception as exc:  # pylint: disable=broad-except
                _LOGGER.error("Unable to connect to Mercury Energy: %s", exc)
                errors["base"] = "cannot_connect"

            if not errors:
                # Update entry and reload integration (data= for compatibility)
                if hasattr(self, "async_update_reload_and_abort"):
                    return self.async_update_reload_and_abort(entry, data=user_input)
                self.hass.config_entries.async_update_entry(entry, data=user_input)
                return self.async_abort(reason="reconfigure_successful")

        schema = vol.Schema(
            {
                vol.Required(CONF_EMAIL, default=entry.data.get(CONF_EMAIL)): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=schema,
            errors=errors,
        )


# Sentinel for "no pin" — vol.In cannot express None as a form value, so the
# empty string is the wire form and is normalised back to None on submit.
ALL_ICPS = ""


def _icp_label(service: Any) -> str:
    """Human-readable choice label: address when Mercury gives us one."""
    address = getattr(service, "address", None)
    return f"{service.service_id} — {address}" if address else str(service.service_id)


class MercuryOptionsFlow(config_entries.OptionsFlow):
    """Options: meter visibility and independent, manually confirmed tariff schedules.

    Deliberately no ``__init__``: ``self.config_entry`` is supplied by the base
    class, and assigning it manually is deprecated since HA 2024.11 (this
    integration's min_ha_version is 2025.11.0).
    """

    def _meter_choices(self) -> dict[str, str]:
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        services = (
            getattr(coordinator, "_all_electricity_services", None)
            or getattr(coordinator, "_discovered_electricity_services", None)
            or []
        )
        return {s.service_id: _icp_label(s) for s in services}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Keep meter visibility separate from each meter's tariff settings."""
        if not self._meter_choices():
            return self.async_abort(reason="icps_not_discovered")
        return self.async_show_menu(
            step_id="init", menu_options=["tariff_meter", "meters"]
        )

    async def async_step_meters(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Optionally limit the integration to one discovered meter."""
        meters = self._meter_choices()
        if not meters:
            return self.async_abort(reason="icps_not_discovered")
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    **self.config_entry.options,
                    CONF_ICP: user_input.get(CONF_ICP) or None,
                },
            )
        choices = {ALL_ICPS: "All ICPs (default)", **meters}
        current = self.config_entry.options.get(CONF_ICP) or ALL_ICPS
        if current not in choices:
            current = ALL_ICPS
        return self.async_show_form(
            step_id="meters",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_ICP, default=current): vol.In(choices),
                }
            ),
        )

    async def async_step_tariff_meter(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Select a meter only when the account has more than one."""
        choices = self._meter_choices()
        if not choices:
            return self.async_abort(reason="icps_not_discovered")
        if len(choices) == 1:
            self._tariff_meter = next(iter(choices))
        elif user_input is not None and user_input.get("tariff_meter") in choices:
            self._tariff_meter = user_input["tariff_meter"]
        else:
            return self.async_show_form(
                step_id="tariff_meter",
                data_schema=vol.Schema(
                    {
                        vol.Required("tariff_meter"): vol.In(choices),
                    }
                ),
                errors={"base": "invalid_meter"} if user_input is not None else {},
            )
        self._tariff_values = dict(
            self.config_entry.options.get(CONF_TARIFF_SCHEDULES, {}).get(
                self._tariff_meter, {}
            )
        )
        # Flex Rates plans get peak/off-peak windows (#41); everything else
        # keeps the day/night form with its network presets.
        if (
            self._tariff_values.get("kind") == KIND_PEAK_OFF_PEAK
            or self._meter_has_peak_rates(self._tariff_meter)
        ):
            return await self.async_step_tariff_peak()
        return await self.async_step_tariff_network()

    def _meter_has_peak_rates(self, service_id: str) -> bool:
        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        data = getattr(coordinator, "data", None)
        if not isinstance(data, dict):
            return False
        prefix = (
            ""
            if service_id == getattr(coordinator, "_primary_service_id", None)
            else f"icp_{_sanitize_for_key(service_id)}_"
        )
        return any(
            data.get(prefix + key) is not None
            for key in ("plan_peak_rate", "plan_off_peak_rate")
        )

    async def async_step_tariff_peak(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Peak windows for a Flex Rates meter; every other time is off-peak.

        Only the current-rate and period sensors use these. Usage is split by
        Mercury itself, so no hours are assumed or classified here.
        """
        # Don't carry a day/night schedule's hours into a peak schedule.
        previous = (
            self._tariff_values
            if self._tariff_values.get("kind") == KIND_PEAK_OFF_PEAK
            else {}
        )
        values = {**previous, "kind": KIND_PEAK_OFF_PEAK}
        errors = {}
        if user_input is not None:
            values.update(user_input)
            try:
                PeakSchedule.from_options(values)
            except (KeyError, ValueError, TypeError):
                errors["base"] = "invalid_peak_windows"
            else:
                schedules = dict(
                    self.config_entry.options.get(CONF_TARIFF_SCHEDULES, {})
                )
                schedules[self._tariff_meter] = values
                return self.async_create_entry(
                    title="",
                    data={
                        **self.config_entry.options,
                        CONF_TARIFF_SCHEDULES: schedules,
                    },
                )
        self._tariff_values = values
        return self.async_show_form(
            step_id="tariff_peak",
            errors=errors,
            description_placeholders={"meter": self._meter_choices()[self._tariff_meter]},
            data_schema=vol.Schema(
                {
                    vol.Required("enabled", default=values.get("enabled", False)): bool,
                    vol.Optional(
                        "peak_windows",
                        default=values.get("peak_windows", vol.UNDEFINED),
                    ): str,
                    vol.Required(
                        "weekend_off_peak",
                        default=values.get("weekend_off_peak", False),
                    ): bool,
                    vol.Required(
                        "time_zone", default=values.get("time_zone", "Pacific/Auckland")
                    ): vol.In(
                        {
                            "Pacific/Auckland": "New Zealand local time (follows daylight saving)",
                            "Etc/GMT-12": "Fixed NZ standard time (UTC+12 all year)",
                        }
                    ),
                }
            ),
        )

    async def async_step_tariff_network(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Apply a suggestion once; saved overrides are never refreshed from it."""
        choices = {
            MANUAL: "Keep current hours / enter manually",
            **{
                key: preset.label + (" — manual hours" if not preset.defaults else "")
                for key, preset in NETWORK_TARIFFS.items()
            },
        }
        errors = {}
        if user_input is not None:
            selected = user_input.get("network_tariff")
            if selected not in choices:
                errors["base"] = "invalid_network"
            else:
                if selected != MANUAL:
                    # Clear old hours even when the new network has no preset:
                    # never attribute another network's hours to this choice.
                    for key in ("night_start", "night_end", "weekend_night"):
                        self._tariff_values.pop(key, None)
                    self._tariff_values.update(
                        network_tariff=selected,
                        network_reviewed=REVIEWED,
                        enabled=False,
                        time_zone="Pacific/Auckland",
                        **NETWORK_TARIFFS[selected].defaults,
                    )
                return await self.async_step_tariff()
        return self.async_show_form(
            step_id="tariff_network",
            description_placeholders={"meter": self._meter_choices()[self._tariff_meter]},
            data_schema=vol.Schema(
                {vol.Required("network_tariff", default=MANUAL): vol.In(choices)}
            ),
            errors=errors,
        )

    async def async_step_tariff(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Configure one meter; never assume another meter has the same tariff."""
        from homeassistant.util import dt as dt_util

        values = dict(self._tariff_values)
        errors = {}
        if user_input is not None:
            values.update(user_input)
            try:
                Schedule.from_options(values)
            except (KeyError, ValueError, TypeError):
                errors["base"] = "invalid_tariff_schedule"
            else:
                schedules = dict(
                    self.config_entry.options.get(CONF_TARIFF_SCHEDULES, {})
                )
                schedules[self._tariff_meter] = values
                return self.async_create_entry(
                    title="",
                    data={
                        **self.config_entry.options,
                        CONF_TARIFF_SCHEDULES: schedules,
                    },
                )
        self._tariff_values = values
        preset = NETWORK_TARIFFS.get(values.get("network_tariff"))
        suggestion = "No network preset selected. Enter your confirmed tariff hours."
        if preset:
            suggestion = (
                f"{preset.label}. {preset.note} "
                f"[Published schedule]({preset.source}) "
                f"(catalogue checked {REVIEWED}). Your saved hours may differ from this suggestion."
            )
        hours = {f"{h:02d}:00": f"{h:02d}:00" for h in range(24)}
        return self.async_show_form(
            step_id="tariff",
            errors=errors,
            description_placeholders={
                "meter": self._meter_choices()[self._tariff_meter],
                "suggestion": suggestion,
            },
            data_schema=vol.Schema(
                {
                    vol.Required("enabled", default=values.get("enabled", False)): bool,
                    vol.Optional(
                        "night_start", default=values.get("night_start", vol.UNDEFINED)
                    ): vol.In(hours),
                    vol.Optional(
                        "night_end", default=values.get("night_end", vol.UNDEFINED)
                    ): vol.In(hours),
                    vol.Required(
                        "weekend_night", default=values.get("weekend_night", False)
                    ): bool,
                    vol.Required(
                        "start_date",
                        default=values.get("start_date", str(dt_util.now().date())),
                    ): str,
                    vol.Required(
                        "time_zone", default=values.get("time_zone", "Pacific/Auckland")
                    ): vol.In(
                        {
                            "Pacific/Auckland": "New Zealand local time (follows daylight saving)",
                            "Etc/GMT-12": "Fixed NZ standard time (UTC+12 all year)",
                        }
                    ),
                }
            ),
        )
