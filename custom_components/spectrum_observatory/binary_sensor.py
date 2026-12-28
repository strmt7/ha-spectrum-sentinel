"""Automation signal for measured power changes, not an intrusion verdict."""

import time

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory

from .sensor import ObservatoryEntity


class SustainedPowerRise(ObservatoryEntity, BinarySensorEntity):
    def __init__(self, entry):
        super().__init__(
            entry, "sustained_power_rise", "Sustained power rise", "mdi:waveform"
        )

    @property
    def available(self):
        return (
            self.runtime.active
            and self.runtime.power.alarm(time.monotonic()) is not None
        )

    @property
    def is_on(self):
        return self.runtime.power.alarm(time.monotonic()) is True


class ExpectedReceiverNotReporting(ObservatoryEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry):
        super().__init__(
            entry,
            "expected_receiver_not_reporting",
            "Expected RF receiver not reporting",
            "mdi:antenna",
        )

    @property
    def available(self):
        return (
            self.runtime.active and self.runtime.receiver_health()["fault"] is not None
        )

    @property
    def is_on(self):
        return self.runtime.receiver_health()["fault"] is True

    @property
    def extra_state_attributes(self):
        health = self.runtime.receiver_health()
        return {
            "not_reporting": [
                row["id"]
                for row in health["receivers"]
                if row["state"] in {"missing", "stale"}
            ],
            "expected": health["expected"],
            "reporting": health["reporting"],
        }


async def async_setup_entry(_hass, entry, async_add_entities):
    async_add_entities([SustainedPowerRise(entry), ExpectedReceiverNotReporting(entry)])
