"""Home Assistant summary sensors; the sidebar does not depend on Recorder."""

import time

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .config_flow import NAME
from .measurements import DOMAIN


class ObservatoryEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry, key, name, icon):
        self.runtime = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=NAME
        )

    async def async_added_to_hass(self):
        self.async_on_remove(
            self.runtime.async_listen(
                self.async_write_ha_state, on_withdraw=self.async_write_ha_state
            )
        )


class CountSensor(ObservatoryEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, entry, key, name, icon, get_value):
        super().__init__(entry, key, name, icon)
        self._get_value = get_value

    @property
    def native_value(self):
        return self._get_value(self.runtime)

    @property
    def available(self):
        return self.runtime.active and self.native_value is not None


class TimedCountSensor(ObservatoryEntity, SensorEntity):
    """Publish count transitions without reading devices or waking other entities."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_available = False
    _attr_native_value = None

    def __init__(self, entry, key, name, icon, get_update, *, bluetooth=False):
        super().__init__(entry, key, name, icon)
        self._get_update = get_update
        self._bluetooth = bluetooth
        self._timer = None
        self._deadline = None

    async def async_added_to_hass(self):
        self.async_on_remove(self._cancel)
        self.async_on_remove(
            self.runtime.async_listen(
                self._update_count,
                bluetooth=self._bluetooth,
                on_withdraw=self._withdraw,
            )
        )
        # Core writes the initial state immediately after this hook.
        self._update_count(publish=False)

    @callback
    def _cancel(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
            self._deadline = None

    @callback
    def _withdraw(self):
        self._cancel()
        if self._attr_available:
            self._attr_native_value = None
            self._attr_available = False
            self.async_write_ha_state()

    @callback
    def _expire(self):
        self._timer = None
        self._deadline = None
        self._update_count()

    @callback
    def _update_count(self, *, publish=True):
        if not self.runtime.active:
            self._cancel()
            return
        count, deadline = self._get_update(time.monotonic())
        if deadline != self._deadline:
            self._cancel()
            if deadline is not None:
                # A timer can wake early. Recheck the window on every callback.
                delay = max(0.001, deadline - time.monotonic())
                self._timer = self.hass.loop.call_later(delay, self._expire)
                self._deadline = deadline
        if count != self._attr_native_value:
            self._attr_native_value = count
            self._attr_available = count is not None
            if publish:
                self.async_write_ha_state()


async def async_setup_entry(_hass, entry, async_add_entities):
    async_add_entities(
        [
            TimedCountSensor(
                entry,
                "wifi_observations",
                "Wi-Fi cache observations",
                "mdi:wifi",
                entry.runtime_data.wifi_count_update,
            ),
            TimedCountSensor(
                entry,
                "ble_advertisers",
                "Recent Bluetooth advertisers",
                "mdi:bluetooth",
                entry.runtime_data.ble.count_update,
                bluetooth=True,
            ),
            CountSensor(
                entry,
                "power_receivers",
                "Reporting power receivers",
                "mdi:antenna",
                lambda r: sum(
                    row["state"] != "stale" for row in r.power.summary(time.monotonic())
                ),
            ),
        ]
    )
