"""Home Assistant summary sensors; the sidebar does not depend on Recorder."""

import time

from homeassistant.components.sensor import SensorEntity, SensorStateClass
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
        self.async_on_remove(self.runtime.async_listen(self.async_write_ha_state))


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
        return self.native_value is not None


async def async_setup_entry(_hass, entry, async_add_entities):
    async_add_entities(
        [
            CountSensor(
                entry,
                "wifi_observations",
                "Wi-Fi cache observations",
                "mdi:wifi",
                lambda r: r.wifi_count(time.monotonic()),
            ),
            CountSensor(
                entry,
                "ble_advertisers",
                "Recent Bluetooth advertisers",
                "mdi:bluetooth",
                lambda r: r.ble.snapshot(time.monotonic())["count"],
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
