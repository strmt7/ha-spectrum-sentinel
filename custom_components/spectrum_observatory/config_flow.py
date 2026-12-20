"""Configuration for an observation-only installation and scoped collector feed."""

import re
import sys
from hashlib import sha256

import probatio
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .measurements import DOMAIN
from .receiver_health import EXPECTED_RECEIVERS, ReceiverListError, parse_receiver_ids

NAME = "Spectrum Observatory"
BLE = "use_bluetooth"
HA_SIGNAL = "use_ha_signal_strength"
MESH = "use_mesh_diagnostics"
WIFI = "use_local_wifi"
ENABLE_FEED = "collector_enabled"
CLEAR_WATCH = "clear_receiver_watch"
KEY = "collector_key"
DIGEST = "key_digest"
EXTERNAL = "external_receivers"
KEY_FORMAT = re.compile(r"[A-Za-z0-9_-]{32,128}\Z")


def preferences(entry):
    return entry.options or entry.data


def _schema(current, *, expand_receiver=False, can_clear=False):
    expected = current.get(EXPECTED_RECEIVERS, ())
    if not isinstance(expected, str):
        expected = ", ".join(expected)
    receiver_fields = {
        probatio.Required(ENABLE_FEED, default=bool(current.get(DIGEST))): bool,
        probatio.Optional(KEY): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
        probatio.Optional(EXPECTED_RECEIVERS, default=expected): TextSelector(),
    }
    if can_clear:
        # Empty optional text can be omitted by the frontend. A separate
        # action distinguishes removal from submitting a collapsed section.
        # On retry, suggest the user's choice without treating a missing
        # checkbox as permission to remove the saved list.
        clear = (
            probatio.Optional(CLEAR_WATCH, description={"suggested_value": True})
            if current.get(CLEAR_WATCH)
            else probatio.Optional(CLEAR_WATCH, default=False)
        )
        receiver_fields[clear] = bool
    return probatio.Schema(
        {
            probatio.Required(BLE, default=current.get(BLE, True)): bool,
            probatio.Optional(HA_SIGNAL, default=current.get(HA_SIGNAL, True)): bool,
            probatio.Optional(MESH, default=current.get(MESH, True)): bool,
            probatio.Required(
                WIFI, default=current.get(WIFI, sys.platform == "linux")
            ): bool,
            probatio.Optional(EXTERNAL, default=dict): section(
                probatio.Schema(receiver_fields),
                {"collapsed": not expand_receiver},
            ),
        }
    )


def _validate(user_input, current):
    receiver = user_input.get(EXTERNAL, {})
    result = {
        BLE: user_input[BLE],
        HA_SIGNAL: user_input.get(HA_SIGNAL, current.get(HA_SIGNAL, True)),
        MESH: user_input.get(MESH, current.get(MESH, True)),
        WIFI: user_input[WIFI],
        DIGEST: "",
    }
    errors = {}
    enabled = receiver.get(ENABLE_FEED, bool(current.get(DIGEST)))
    if receiver.get(CLEAR_WATCH):
        result[EXPECTED_RECEIVERS] = []
    else:
        try:
            result[EXPECTED_RECEIVERS] = list(
                parse_receiver_ids(receiver.get(EXPECTED_RECEIVERS, ""))
            )
        except ReceiverListError as error:
            if current.get(DIGEST) and not enabled:
                # An unrelated watch edit must not block explicit revocation.
                result[EXPECTED_RECEIVERS] = list(current.get(EXPECTED_RECEIVERS, ()))
            else:
                errors[EXPECTED_RECEIVERS] = error.code
    if enabled:
        new_key = receiver.get(KEY, "")
        if new_key and KEY_FORMAT.fullmatch(new_key):
            result[DIGEST] = sha256(new_key.encode("ascii")).hexdigest()
        elif not new_key and current.get(DIGEST):
            result[DIGEST] = current[DIGEST]
        else:
            errors[KEY] = "invalid_key" if new_key else "missing_key"
    elif receiver.get(KEY) and not current.get(DIGEST):
        # A first key with intake off would be discarded silently. Always
        # allow revocation of an existing key, even with an autofilled field.
        errors[KEY] = "input_disabled"
    if errors:
        errors["base"] = next(iter(errors.values()))
    return result, errors


def _shown(current, user_input):
    if user_input is None:
        return current
    receiver = user_input.get(EXTERNAL, {})
    return {
        **current,
        **user_input,
        CLEAR_WATCH: receiver.get(CLEAR_WATCH, False),
        DIGEST: receiver.get(ENABLE_FEED, bool(current.get(DIGEST))),
        EXPECTED_RECEIVERS: receiver.get(
            EXPECTED_RECEIVERS, current.get(EXPECTED_RECEIVERS, ())
        ),
    }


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
        return self.async_show_form(
            step_id="user",
            data_schema=_schema(_shown({}, user_input), expand_receiver=bool(errors)),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(_entry):
        return SpectrumOptionsFlow()


class SpectrumOptionsFlow(config_entries.OptionsFlow):
    """Apply a form only to the preferences that supplied its defaults."""

    _opened_preferences = None

    async def async_step_init(self, user_input=None):
        current = preferences(self.config_entry)
        # Core replaces the mapping on change, even if a later edit restores
        # the same values. Keep the original across validation retries.
        if self._opened_preferences is None:
            self._opened_preferences = current
        elif self._opened_preferences is not current:
            return self.async_abort(reason="options_changed")

        errors = {}
        if user_input is not None:
            result, errors = _validate(user_input, current)
            if not errors:
                return self.async_create_entry(title="", data=result)
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(
                _shown(current, user_input),
                expand_receiver=bool(errors),
                can_clear=bool(current.get(EXPECTED_RECEIVERS)),
            ),
            errors=errors,
        )
