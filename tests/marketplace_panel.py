"""Follow the installed module and synthetic readings through real Core."""

import asyncio
import gzip
import json
import sys
import time
from functools import partial
from hashlib import sha256
from unittest.mock import patch

import wifi_hwsim
from ha_bluetooth import (
    BEACON,
    advertise,
    isolated_scanners,
    read_only_cache,
    scanner_rows,
)
from ha_fixture import DOMAIN, ORIGIN, ws_call
from ha_lifecycle import count_entity
from ha_mesh import mixed_mesh
from habluetooth import BaseHaRemoteScanner, BluetoothScanningMode
from homeassistant.helpers import entity_registry
from marketplace_smoke import PANEL
from wifi_station_fixture import attr, message, n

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


async def wifi_frames(hass, entry, admin, ids):
    """No APs. Pair independent in-use survey counters on the first interface."""
    runtime = entry.runtime_data
    integration = sys.modules[type(runtime).__module__]
    kernel = sys.modules[f"custom_components.{DOMAIN}.nl80211"]
    flags = sys.modules[f"custom_components.{DOMAIN}.wifi_interface_flags"]
    entity = count_entity(entry, "wifi_observations")
    frames = []
    inventory = kernel.PhyInventory(
        channels=tuple(
            kernel.PhyChannel(phy, 1, 5180000, False, tx_limit_mbm=2300)
            for _, _, phy, _, _ in wifi_hwsim.RADIOS
        )
    )
    counts = {"up": 3, "down": 2, "unknown": 0}

    def dump(family, command, index, deadline, *, wdev=None):
        reply = wifi_hwsim.dump(family, command, index, deadline, wdev=wdev)
        if command != 50 or index != 2 or sample is None:
            return reply
        # mac80211_hwsim supplied no survey. These counters and noise
        # values are a separate simulation of a driver with that feature.
        active, busy = sample
        info = (
            n(1, 5180) + n(2, -96, "b") + attr(3) + n(4, active, "Q") + n(5, busy, "Q")
        )
        return [message(51, n(3, index), n(153, wdev, "Q"), attr(84, info))]

    with (
        patch.object(
            kernel,
            "read_snapshot",
            side_effect=partial(kernel.read_snapshot, dump=dump),
        ) as read,
        patch.object(
            kernel,
            "read_station_snapshot",
            new=partial(kernel.read_station_snapshot, dump=wifi_hwsim.dump),
        ),
        patch.object(kernel, "read_phy_inventory", return_value=inventory),
        patch.object(
            flags, "read_flags", return_value={"state": "reported", "counts": counts}
        ),
    ):
        for at, (sample, percent) in enumerate(
            (
                (None, None),
                ((100, 25), None),
                ((200, 25), 0),
                ((300, 49), 24),
                (None, None),
                ((500, 60), None),
                ((600, 97), 37),
            )
        ):
            await runtime.async_refresh()
            if not at:
                runtime.wifi_hardware._next_due = runtime.wifi_link._next_due = None
                await runtime.wifi_hardware.async_refresh()
                await runtime.wifi_link.async_refresh()
            frame = await ws_call(
                admin, next(ids), DOMAIN + "/snapshot", view="summary"
            )
            assert read.call_count == at + 1
            [wifi] = frame["wifi_sources"]
            assert wifi["backend"] == "nl80211" and wifi["state"] == "waiting"
            assert wifi["count"] is frame["trends"][-1]["wifi"] is None
            assert hass.states.get(entity.entity_id).state == "unavailable"
            assert frame["alarm"] is None and not frame["power_sources"]
            assert frame["wifi_hardware"]["interfaces"]["counts"] == counts
            assert wifi["interface_total"] == 5 and len(wifi["interfaces"]) == 4
            for row in wifi["interfaces"]:
                assert not row["channels"] and row["tx_queue"]["backlog_packets"] == 0
                assert row["tx_levels"] == [
                    {"mbm": 0 if row["local_phy"] % 2 else 2000}
                ]
                if row["name"] != "radio-2" or sample is None:
                    assert not row["survey"]
            primary = next(
                row for row in wifi["interfaces"] if row["name"] == "radio-2"
            )
            if sample:
                [reading] = primary["survey"]
                assert reading["frequency_mhz"] == 5180 and reading["noise_dbm"] == -96
                assert reading["busy_pct"] == percent
                if percent is None:
                    assert reading["busy_issue"] == "baseline"
                else:
                    assert reading["busy_ms"] == percent and reading["active_ms"] == 100
            frames.append(frame)

    # Same VM's iw listing with no survey. Exercise the local fallback in
    # Core, without calling an OS command or changing the relay contract.
    with patch.object(integration, "run_iw", new=wifi_hwsim.iw):
        await runtime.async_refresh()
        fallback = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        [wifi] = fallback["wifi_sources"]
        assert wifi["backend"] == "iw" and wifi["state"] == "waiting"
        assert len(wifi["interfaces"]) == 4 and wifi["count"] is None
        assert all(
            row["tx_queue"] == {"backlog_bytes": 0, "backlog_packets": 0}
            for row in wifi["interfaces"]
        )
    print(
        "PASS: empty Wi-Fi cache kept zero, busy, missing and resumed surveys separate from settings"
    )
    return frames


async def mesh_frames(hass, entry, session, admin, ids):
    """Exercise a partial network, a different failure and full recovery."""
    runtime = entry.runtime_data
    module = sys.modules[type(runtime.mesh).__module__]
    frames = []
    period = module.CHECK_INTERVAL
    start = time.monotonic() - 2 * period
    wall = time.time() - 2 * period
    background_ms = int((wall - period) * 1000)
    # Keep three checks inside the stale window without changing Core's clock.
    cache = runtime.mesh = module.MeshCache(hass)

    async def record():
        offset = len(frames) * period
        cache.refresh(at=wall + offset, steady=start + offset)
        frame = await ws_call(admin, next(ids), DOMAIN + "/snapshot", view="summary")
        rows = [r for r in frame["receiver_paths"]["rows"] if r["kind"] == "mesh_cache"]
        assert all(
            r["basis"] == "cache_check" and r["at"] == wall + offset for r in rows
        )
        assert not frame["power_sources"] and frame["alarm"] is None
        assert "fixture-private" not in json.dumps(frame)
        [zigbee] = [r for r in rows if r["family"] == "zigbee"]
        assert zigbee["rssi_dbm"] == [-68, -68] and zigbee["tx_power_dbm"] == 0
        [thread] = [r for r in rows if r["family"] == "thread_router"]
        assert thread["state"] == "loaded" and thread["routers"] == 1
        controllers = {r["source"]: r for r in rows if r["family"] == "zwave"}
        sibling = controllers["Controller 2"]
        assert sibling["rx"] == 0 and sibling["background_dbm"] == [[0, -95]]
        assert sibling["background_updated_ms"] == background_ms
        first = controllers["Controller 1"]
        matter = [r for r in rows if r["family"].startswith("matter")]
        frames.append(frame)
        return first, matter

    with mixed_mesh(hass, session, background_ms=background_ms) as (controller, server):
        with patch.object(controller, "driver", None):
            warning, transports = await record()
            assert warning["driver_not_ready"] is True and "rx" not in warning
            assert len(transports) == 3 and all(
                r["state"] == "reported" for r in transports
            )
        with patch.object(
            server, "get_nodes", side_effect=ConnectionResetError("fixture-private")
        ):
            ready, [unavailable] = await record()
            assert ready["rx"] == 0 and "driver_not_ready" not in ready
            assert unavailable["node_list_unavailable"] is True
            assert (
                unavailable["state"] == "unavailable" and "rssi_dbm" not in unavailable
            )
        recovered, restored = await record()
        assert recovered["state"] == "reported" and recovered["rx"] == 0
        for before, after in zip(transports, restored, strict=True):
            assert 2 * period <= before["check_age_s"] < module.CHECK_TTL
            assert 0 <= after["check_age_s"] < period
            assert after == {
                **before,
                "at": wall + 2 * period,
                "check_age_s": after["check_age_s"],
            }
        history = frames[-1]["mesh_history"]
        assert history["zwave"] == [[0, "partial"], [1, "reported"]]
        assert history["matter"] == [
            [0, "reported"],
            [1, "unavailable"],
            [2, "reported"],
        ]
    print(
        "PASS: installed mesh diagnostics kept sibling readings through controller and Matter recovery"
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
