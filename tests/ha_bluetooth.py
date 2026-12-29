"""Use the Core Bluetooth API with synthetic advertisements and no radio."""

import time
from contextlib import contextmanager
from unittest.mock import patch

from habluetooth import BluetoothManager, set_manager
from homeassistant.components import bluetooth
from homeassistant.components.bluetooth.const import DATA_MANAGER

BEACON = "02:00:00:00:02:01"


class FixtureManager(BluetoothManager):
    def _discover_service_info(self, _info):
        # No config flows, devices or listeners outside this fixture.
        pass


@contextmanager
def isolated_scanners(hass, runtime):
    """Keep the manager, registrations and anonymous aliases in this case."""
    assert DATA_MANAGER not in hass.data
    manager = FixtureManager()
    registrations = []
    set_manager(manager)
    hass.data[DATA_MANAGER] = manager
    try:
        yield manager, registrations
    finally:
        while registrations:
            registrations.pop()()
        manager.async_stop()
        del hass.data[DATA_MANAGER]
        set_manager(None)
        runtime.ble.clear()
        runtime.async_publish()


@contextmanager
def read_only_cache(hass):
    """Let Core select the reports. Forbid a second discovery path."""
    forbid_radio = AssertionError(
        "Spectrum Sentinel must not start or subscribe a scanner"
    )
    with (
        patch.object(hass.config, "components", hass.config.components | {"bluetooth"}),
        patch.object(bluetooth, "async_get_scanner", side_effect=forbid_radio) as start,
        patch.object(
            bluetooth, "async_register_callback", side_effect=forbid_radio
        ) as subscribe,
        patch.object(
            bluetooth, "async_scanner_devices_by_address", side_effect=forbid_radio
        ) as by_address,
    ):
        yield
        # A provider exception may have been handled by the integration.
        for operation in (start, subscribe, by_address):
            operation.assert_not_called()


def advertise(scanner, strength, *, beacon_address=BEACON, age=0.0):
    scanner._async_on_advertisement(
        beacon_address,
        strength,
        "Synthetic beacon",
        [],
        {},
        {42: b"fixture"},
        0 if strength == -42 else 8,
        {},
        time.monotonic() - age,
    )


def scanner_rows(snapshot):
    return [
        row
        for row in snapshot["receiver_paths"]["rows"]
        if row["kind"] == "ble_scanner"
    ]
