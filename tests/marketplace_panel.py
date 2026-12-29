"""Follow the installed module and synthetic readings through real Core."""

import asyncio
import gzip
import json
from hashlib import sha256

from ha_bluetooth import (
    BEACON,
    advertise,
    isolated_scanners,
    read_only_cache,
    scanner_rows,
)
from ha_fixture import DOMAIN, ORIGIN, ws_call
from ha_lifecycle import count_entity
from habluetooth import BaseHaRemoteScanner, BluetoothScanningMode
from homeassistant.helpers import entity_registry
from marketplace_smoke import PANEL

ATTRIBUTES = {
    "device_class": "signal_strength",
    "unit_of_measurement": "dBm",
    "friendly_name": "hidden-fixture-label",
}


def existing_signal(hass, value="-64"):
    registry = entity_registry.async_get(hass)
    key = registry.async_get_or_create(
        "sensor",
        "fixture_radio",
        "private_fixture",
        suggested_object_id="private_fixture",
    ).entity_id
    hass.states.async_set(key, value, ATTRIBUTES)
    return key


async def panel_url(admin, ids):
    panel = (await ws_call(admin, next(ids), "get_panels"))[PANEL]
    url = panel["config"]["_panel_custom"]["module_url"]
    assert panel["require_admin"] and url.partition("?")[0] == f"/{DOMAIN}/panel.js"
    return ORIGIN + url


async def installed_module(client, admin, ids):
    url = await panel_url(admin, ids)
    async with client.get(
        url, headers={"Accept-Encoding": "gzip"}, auto_decompress=False
    ) as response:
        assert response.status == 200 and response.content_type == "text/javascript"
        assert response.headers["Content-Encoding"] == "gzip"
        assert "Accept-Encoding" in response.headers["Vary"]
        assert "no-cache" in response.headers["Cache-Control"]
        etag = response.headers["ETag"]
        compressed = await response.read()
        source = gzip.decompress(compressed)
        assert len(compressed) < len(source)
        digest = sha256(source).hexdigest()
        assert url == f"{ORIGIN}/{DOMAIN}/panel.js?sha256={digest}"
    async with client.get(url, headers={"If-None-Match": etag}) as response:
        assert response.status == 304 and await response.read() == b""
        assert response.headers["ETag"] == etag
    async with client.get(
        url,
        headers={
            "Accept-Encoding": "gzip;q=0, identity",
            "If-None-Match": '"previous"',
        },
    ) as response:
        assert response.status == 200 and "Content-Encoding" not in response.headers
        assert await response.read() == source
    return digest


async def bluetooth_frames(hass, entry, admin, ids):
    """Distinguish a valid zero, a saved report and a missing scanner."""
    runtime = entry.runtime_data
    entity = count_entity(entry, "ble_advertisers")
    source = "02:00:00:00:01:01"
    frames = []

    async def record(state, count, scanning=None):
        await runtime.async_refresh()
        frame = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        ble = frame["ble"]
        assert (ble["state"], ble["count"]) == (state, count)
        expected = "unavailable" if count is None else str(count)
        assert hass.states.get(entity.entity_id).state == expected
        assert frame["trends"][-1]["ble"] == count
        assert frame["alarm"] is None and not frame["power_sources"]
        rows = scanner_rows(frame)
        if scanning is None:
            assert not rows and ble["scanners"] == 0
        else:
            [row] = rows
            assert row["source"] == "BLE scanner 1"
            assert row["scan_state"] == ("scanning" if scanning else "not_scanning")
            assert row["mode"] == "passive"
            assert row["state"] == ("reported" if count else "no_selected")
        payload = json.dumps(frame)
        assert all(
            value not in payload for value in (source, BEACON, "Synthetic beacon")
        )
        frames.append(frame)
        return ble

    def register(manager, registrations):
        scanner = BaseHaRemoteScanner(
            source,
            source,
            current_mode=BluetoothScanningMode.PASSIVE,
            requested_mode=BluetoothScanningMode.PASSIVE,
        )
        registrations.append(manager.async_register_scanner(scanner))
        return scanner

    with (
        isolated_scanners(hass, runtime) as (manager, registrations),
        read_only_cache(hass),
    ):
        scanner = register(manager, registrations)
        zero = await record("waiting", 0, True)
        assert zero["signal_count"] == 0 and zero["median_dbm"] is None
        advertise(scanner, -42)
        reading = await record("fresh", 1, True)
        assert reading["median_dbm"] == -42 and reading["advertiser_tx"]["min_dbm"] == 0
        scanner.scanning = False
        paused = await record("fresh", 1, False)
        assert paused["strongest_dbm"] == -42
        registrations.pop()()
        missing = await record("no_scanner", None)
        assert missing.get("median_dbm") is None
        replacement = register(manager, registrations)
        advertise(replacement, -55)
        recovered = await record("fresh", 1, True)
        assert (
            recovered["strongest_dbm"] == -55
            and recovered["advertiser_tx"]["min_dbm"] == 8
        )
    print(
        "PASS: Bluetooth zero, reading, pause, removal and return agreed with the entity"
    )
    return frames


async def signal_frames(hass, entry, admin, ids, key):
    first_at = hass.states.get(key).last_reported.timestamp()
    frames = []
    for value in (-64, None, -55):
        if value is None:
            hass.states.async_set(key, "unavailable", ATTRIBUTES)
            # The change listener must interrupt the reading before another poll.
            await asyncio.sleep(0)
        elif frames:
            hass.states.async_set(key, str(value), ATTRIBUTES)
            entry.runtime_data.async_tick()
        frame = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        assert frame["view"] == "summary" and frame["alarm"] is None
        payload = json.dumps(frame)
        assert key not in payload and ATTRIBUTES["friendly_name"] not in payload
        [sensor] = [
            row for row in frame["receiver_paths"]["rows"] if row["kind"] == "ha_signal"
        ]
        assert sensor["basis"] == "ha_report" and sensor["source"] == "HA signal 1"
        assert "previous_report" not in sensor
        if value is None:
            assert sensor["state"] == "unavailable" and "signal_dbm" not in sensor
            assert sensor["reading_issue"] == "unavailable"
            assert sensor["at"] == first_at
        else:
            assert sensor["state"] == "reported" and sensor["signal_dbm"] == value
            assert sensor["at"] == hass.states.get(key).last_reported.timestamp()
            if frames:
                assert sensor["resumed_after_gap"] and sensor["at"] > first_at
        frames.append(frame)

    return frames
