"""Configuration for an observation-only installation and scoped collector feed."""

import re
import sys
from hashlib import sha256

import probatio
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import entity_registry
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .managed_signals import MAX_TRACKED, signal_unit
from .measurements import DOMAIN
from .receiver_health import EXPECTED_RECEIVERS, ReceiverListError, parse_receiver_ids

NAME = "Spectrum Observatory"
BLE = "use_bluetooth"
HA_SIGNAL = "use_ha_signal_strength"
SIGNAL_IDS = "signal_registry_ids"
SELECTION = "signal_selection"
SENSORS = "signal_entities"
AUTOMATIC = "automatic_signals"
COMPACT = "remove_missing_signals"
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


def _signal_fields(current, opened):
    edits = current.get(SELECTION, {})
    fields = {
        probatio.Optional(
            SENSORS, default=edits.get(SENSORS, list(opened))
        ): EntitySelector(
            EntitySelectorConfig(
                multiple=True,
                reorder=True,
                filter={
                    "domain": "sensor",
                    "device_class": "signal_strength",
                    "unit_of_measurement": ["dBm", "dB"],
                },
            )
        )
    }
    if opened and len(opened) < len(current[SIGNAL_IDS]):
        fields[probatio.Optional(COMPACT, default=False)] = bool
    if current.get(SIGNAL_IDS):
        reset = (
            probatio.Optional(AUTOMATIC, description={"suggested_value": True})
            if edits.get(AUTOMATIC)
            else probatio.Optional(AUTOMATIC, default=False)
        )
        fields[reset] = bool
    return probatio.Schema(fields)


def _resolve_signals(hass, edits, saved, opened):
    if edits.get(AUTOMATIC):
        return [], None
    picked = edits.get(SENSORS)
    if picked is None or picked == list(opened):
        # An untouched form must keep missing slots and never follow a
        # replacement that has taken a saved sensor's old entity ID.
        if edits.get(COMPACT) and opened:
            return list(opened.values()), None
        return saved, None
    if not picked:
        return saved, "choose_automatic"
    if len(picked) > MAX_TRACKED:
        return saved, "too_many_signals"
    registry = entity_registry.async_get(hass)
    owners = []
    for key in picked:
        entry = registry.async_get(key)
        if (
            entry is None
            or entry.domain != "sensor"
            or entry.platform == DOMAIN
            or (key in opened and opened[key] != entry.id)
        ):
            return saved, "invalid_signal"
        # A saved owner can stay in the list while it has no usable state.
        # The observer checks eligibility again before accepting any reading.
        if entry.id not in opened.values() and (
            entry.disabled
            or (state := hass.states.get(entry.entity_id)) is None
            or state.last_reported < entry.created_at
            or signal_unit(state.attributes) is None
        ):
            return saved, "invalid_signal"
        if entry.id in owners:
            return saved, "duplicate_signal"
        owners.append(entry.id)
    return owners, None


def _schema(
    current,
    *,
    expand_receiver=False,
    can_clear=False,
    opened=None,
    expand_signals=False,
):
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
    fields = {
        probatio.Required(BLE, default=current.get(BLE, True)): bool,
        probatio.Optional(HA_SIGNAL, default=current.get(HA_SIGNAL, True)): bool,
        probatio.Optional(MESH, default=current.get(MESH, True)): bool,
        probatio.Required(
            WIFI, default=current.get(WIFI, sys.platform == "linux")
        ): bool,
    }
    # An empty default on the section shadows all nested defaults and
    # suggestions in Home Assistant's form, including saved selections.
    if opened is not None:
        fields[probatio.Optional(SELECTION)] = section(
            _signal_fields(current, opened), {"collapsed": not expand_signals}
        )
    fields[probatio.Optional(EXTERNAL)] = section(
        probatio.Schema(receiver_fields), {"collapsed": not expand_receiver}
    )
    return probatio.Schema(fields)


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
    elif EXPECTED_RECEIVERS not in receiver:
        # A client may submit the top-level switches without the section.
        result[EXPECTED_RECEIVERS] = list(current.get(EXPECTED_RECEIVERS, ()))
    else:
        try:
            result[EXPECTED_RECEIVERS] = list(
                parse_receiver_ids(receiver[EXPECTED_RECEIVERS])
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
        saved = current.get(SIGNAL_IDS, [])
        # Core replaces the mapping on change, even if a later edit restores
        # the same values. Keep the original across validation retries.
        if self._opened_preferences is None:
            self._opened_preferences = current
            registry = entity_registry.async_get(self.hass)
            self._opened_signals = {
                entry.entity_id: owner
                for owner in saved
                if (entry := registry.async_get(owner)) is not None
                and entry.id == owner
            }
            self._missing_positions = ", ".join(
                f"HA signal {number}"
                for number, owner in enumerate(saved, 1)
                if owner not in self._opened_signals.values()
            )
        elif self._opened_preferences is not current:
            return self.async_abort(reason="options_changed")

        errors = {}
        signal_error = None
        if user_input is not None:
            result, errors = _validate(user_input, current)
            selected, signal_error = _resolve_signals(
                self.hass, user_input.get(SELECTION, {}), saved, self._opened_signals
            )
            # Invalid sensor edits must not block revoking an existing key.
            if signal_error and not (current.get(DIGEST) and not result[DIGEST]):
                errors[SENSORS] = signal_error
                errors.setdefault("base", signal_error)
            if selected:
                result[SIGNAL_IDS] = selected
            if not errors:
                # Until the first edit, entry.data already supplies these
                # settings. Copying them into empty options triggers a reload
                # and drops the receiver baselines and recent events.
                if not self.config_entry.options and result == current:
                    result = {}
                return self.async_create_entry(title="", data=result)
        return self.async_show_form(
            step_id="init",
            description_placeholders={"missing_positions": self._missing_positions},
            data_schema=_schema(
                _shown(current, user_input),
                expand_receiver=KEY in errors or EXPECTED_RECEIVERS in errors,
                can_clear=bool(current.get(EXPECTED_RECEIVERS)),
                opened=self._opened_signals,
                expand_signals=bool(signal_error),
            ),
            errors=errors,
        )
