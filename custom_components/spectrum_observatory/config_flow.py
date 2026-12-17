"""Configuration for an observation-only installation and scoped collector feed."""

import re
from hashlib import sha256

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .measurements import DOMAIN
from .receiver_health import EXPECTED_RECEIVERS, parse_receiver_ids

NAME = "Spectrum Observatory"
BLE = "use_bluetooth"
HA_SIGNAL = "use_ha_signal_strength"
MESH = "use_mesh_diagnostics"
WIFI = "use_local_wifi"
ENABLE_FEED = "collector_enabled"
KEY = "collector_key"
DIGEST = "key_digest"
KEY_FORMAT = re.compile(r"[A-Za-z0-9_-]{32,128}\Z")


def preferences(entry):
    return entry.options or entry.data


def _schema(current):
    expected = current.get(EXPECTED_RECEIVERS, ())
    if not isinstance(expected, str):
        expected = ", ".join(expected)
    return vol.Schema(
        {
            vol.Required(BLE, default=current.get(BLE, True)): bool,
            vol.Optional(HA_SIGNAL, default=current.get(HA_SIGNAL, True)): bool,
            vol.Optional(MESH, default=current.get(MESH, True)): bool,
            vol.Required(WIFI, default=current.get(WIFI, False)): bool,
            vol.Required(ENABLE_FEED, default=bool(current.get(DIGEST))): bool,
            vol.Optional(KEY): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Optional(EXPECTED_RECEIVERS, default=expected): TextSelector(),
        }
    )


def _validate(user_input, current):
    result = {
        BLE: user_input[BLE],
        HA_SIGNAL: user_input.get(HA_SIGNAL, current.get(HA_SIGNAL, True)),
        MESH: user_input.get(MESH, current.get(MESH, True)),
        WIFI: user_input[WIFI],
        DIGEST: "",
    }
    errors = {}
    try:
        result[EXPECTED_RECEIVERS] = list(
            parse_receiver_ids(user_input.get(EXPECTED_RECEIVERS, ""))
        )
    except ValueError:
        errors[EXPECTED_RECEIVERS] = "invalid_receivers"
    if user_input[ENABLE_FEED]:
        new_key = user_input.get(KEY, "")
        if new_key and KEY_FORMAT.fullmatch(new_key):
            result[DIGEST] = sha256(new_key.encode("ascii")).hexdigest()
        elif not new_key and current.get(DIGEST):
            result[DIGEST] = current[DIGEST]
        else:
            errors[KEY] = "invalid_key"
    return result, errors


class SpectrumConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            result, errors = _validate(user_input, {})
            if not errors:
                return self.async_create_entry(title=NAME, data=result)
        shown = {
            **(user_input or {}),
            DIGEST: bool((user_input or {}).get(ENABLE_FEED)),
        }
        return self.async_show_form(
            step_id="user", data_schema=_schema(shown), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(_entry):
        return SpectrumOptionsFlow()


class SpectrumOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        current = preferences(self.config_entry)
        errors = {}
        if user_input is not None:
            result, errors = _validate(user_input, current)
            if not errors:
                return self.async_create_entry(title="", data=result)
        shown = (
            current
            if user_input is None
            else {**user_input, DIGEST: user_input[ENABLE_FEED]}
        )
        return self.async_show_form(
            step_id="init", data_schema=_schema(shown), errors=errors
        )
