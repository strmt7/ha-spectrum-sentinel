"""Exercise actual HA/native mesh cache models without connecting any companion."""

import asyncio
import json
import shutil
import tempfile
import time
from datetime import UTC, datetime
from importlib.metadata import version
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from weakref import proxy

import bellows.types as bellows_types
import zigpy_deconz.types as deconz_types
from aiohttp import ClientSession
from core_target import require_core
from ha_fixture import login_ws, ws_call
from homeassistant import config_entries
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.bootstrap import async_setup_hass
from homeassistant.components.matter import MatterEntryData
from homeassistant.components.zha.const import DATA_ZHA
from homeassistant.components.zha.helpers import HAZHAData
from homeassistant.components.zwave_js import helpers as zwave_helpers
from homeassistant.helpers import device_registry as dr
from homeassistant.runner import RuntimeConfig
from marketplace_smoke import COMPONENT, DOMAIN, SRC
from matter_replay import replay
from matter_server.client.client import MatterClient
from matter_server.client.models.node import MatterNode
from matter_server.common.models import MatterNodeData
from zha.application.gateway import Gateway
from zha.zigbee.device import ZigbeeDevice
from zigpy.device import Device
from zigpy.state import State
from zigpy.types import EUI64, NWK, ZigbeePacket
from zigpy.zdo.types import LogicalType, NodeDescriptor
from zigpy_znp.commands import AF
from zwave_js_server.client import Client as ZwaveClient
from zwave_js_server.model.controller import Controller


async def no_device_io(*args, **kwargs):
    raise AssertionError("An observation attempted a live command")


def seeded_entry(
    hass, domain, runtime, *, state=config_entries.ConfigEntryState.LOADED
):
    entry = config_entries.ConfigEntry(
        domain=domain,
        version=1,
        minor_version=1,
        title=f"Synthetic {domain}",
        data={},
        options={},
        discovery_keys={},
        subentries_data=[],
        unique_id=None,
        source=config_entries.SOURCE_USER,
        state=state,
    )
    entry.runtime_data = runtime
    # Only seed the observed registry entry; async_add would start hardware setup.
    hass.config_entries._entries[entry.entry_id] = entry
    return entry


def seed_zha(hass):
    # Actual cache getters with a synthetic zigpy packet report. No controller
    # application is constructed, so even an unintended radio open cannot run.
    gateway = object.__new__(Gateway)
    radio = object.__new__(ZigbeeDevice)
    gateway.application_controller = SimpleNamespace(
        state=State(), register_callback_listener=lambda *args, **kwargs: None
    )
    radio._zigpy_device = Device(gateway.application_controller, EUI64([0] * 8), NWK(1))
    radio._zigpy_device._should_filter_packet = lambda packet: True
    info = gateway.state.network_info
    params = bellows_types.EmberNetworkParameters(radioChannel=15, radioTxPower=0)
    info.channel, info.tx_power = params.radioChannel, params.radioTxPower
    radio._zigpy_device.packet_received(
        ZigbeePacket(rssi=bellows_types.int8s(-68), lqi=bellows_types.uint8_t(142))
    )
    gateway._devices = {"fixture-private-zigbee-id": radio}
    hass.data[DATA_ZHA] = HAZHAData(gateway_proxy=SimpleNamespace(gateway=gateway))
    return seeded_entry(hass, "zha", None)


_home_ids = count(1001)


def seed_zwave(hass, session):
    client = ZwaveClient("ws://127.0.0.1:9", session)
    client.connect = no_device_io
    client._client = SimpleNamespace(closed=False)
    controller = Controller(client, {"nodes": [], "controller": {}})
    assert (
        controller.statistics.messages_rx == 0 and "statistics" not in controller.data
    )
    controller.update(
        {
            "homeId": next(_home_ids),
            "ownNodeId": 1,
            "supportsLongRange": True,
            "supportsLongRangeAutoChannelSelection": True,
            "longRangeChannel": 255,
            "maxLongRangePowerlevel": 12.3,
            "maxPayloadSize": 46,
            "maxPayloadSizeLR": 150,
            "statistics": {
                "messagesTX": 8,
                "messagesRX": 0,
                "messagesDroppedRX": 0,
                "messagesDroppedTX": 3,
                "NAK": 1,
                "CAN": 2,
                "timeoutACK": 3,
                "timeoutResponse": 4,
                "timeoutCallback": 5,
                "backgroundRSSI": {
                    "timestamp": 1800000000000,
                    "channel0": {"current": -95, "average": -96},
                    "channel1": {"current": 127, "average": 0},
                    "channel2": {"current": 126, "average": 0},
                    "channel3": {"current": 125, "average": -128},
                },
            },
        }
    )
    client.driver = SimpleNamespace(controller=controller)
    entry = seeded_entry(hass, "zwave_js", SimpleNamespace(client=client))
    node = SimpleNamespace(client=client, node_id=1, is_controller_node=True)
    controller.nodes[1] = node
    registry = dr.async_get(hass)
    for node_id in (2, 1):
        registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("zwave_js", f"{controller.home_id}-{node_id}")},
        )
    return entry


def matter_node(i, now, available, attrs):
    # Synthetic root device descriptor for the reduced endpoint-zero cache.
    attributes = {"0/29/0": [{"0": 22, "1": 1}], **attrs}
    return MatterNode(
        MatterNodeData(i, now, now, 1, available=available, attributes=attributes)
    )


def seed_matter(hass, session):
    client = MatterClient("ws://127.0.0.1:9", session)
    client.connect = no_device_io
    client.read_attribute = no_device_io
    client.connection._ws_client = SimpleNamespace(closed=False)
    now = datetime.now(UTC)
    reports = (
        ({"0/53/0": 20, "0/53/1": 2, "0/53/36": 12, "0/53/38": 0, "0/53/54": 3}, True),
        # A multi-endpoint node must not suppress the other transports.
        (
            {
                **{f"{ep}/29/0": [{"0": 256, "1": 1}] for ep in range(1, 33)},
                "0/29/3": list(range(1, 33)),
                "0/54/2": 5,
                "0/54/4": -57,
                "0/54/3": 6,
                "1/54/3": 1,
                "2/54/3": 6,
                "0/54/5": 0,
                "0/54/6": 7,
            },
            True,
        ),
        ({"0/55/2": 0}, True),
        ({"0/54/4": -3}, False),
    )
    for i, (attrs, available) in enumerate(reports, 1):
        client._nodes[i] = matter_node(i, now, available, attrs)
    assert len(client._nodes[2].endpoints) == 33
    runtime = MatterEntryData(
        adapter=SimpleNamespace(matter_client=client), listen_task=None
    )
    return seeded_entry(hass, "matter", runtime)


def check_zigbee(gateway, device, module):
    """Feed native packet metadata only. Stop before any payload handling."""
    packet = device._zigpy_device
    assert module.zha_row(gateway) == {
        "family": "zigbee",
        "state": "no_data",
        "network_channel": 15,
        "tx_power_dbm": 0,
    }
    (lqi_type,) = (
        field.type for field in AF.IncomingMsg.Callback.schema if field.name == "LQI"
    )
    for n in range(256):
        raw = bytes([n])
        lqi, _ = lqi_type.deserialize(raw)
        packet.rssi = None
        packet.packet_received(ZigbeePacket(lqi=lqi))
        row = module.zha_row(gateway)
        assert row["lqi"] == (n, n) and "rssi_dbm" not in row
        assert type(row["lqi"][0]) is int and row["lqi_reports"] == 1
        rssi, _ = deconz_types.int8s.deserialize(raw)
        quality, _ = deconz_types.uint8_t.deserialize(raw)
        packet.packet_received(ZigbeePacket(lqi=quality, rssi=rssi))
        row = module.zha_row(gateway)
        assert row["lqi"] == (n, n)
        expected = int.from_bytes(raw, signed=True)
        if expected <= 0:
            assert (
                row["rssi_dbm"] == (expected, expected)
                and type(row["rssi_dbm"][0]) is int
            )
        else:
            assert "rssi_dbm" not in row and "rssi_reports" not in row
    packet.lqi, packet.rssi = bellows_types.int8s(1), bellows_types.uint8_t(0)
    assert module.zha_row(gateway)["state"] == "no_data"
    packet.packet_received(
        ZigbeePacket(rssi=bellows_types.int8s(-68), lqi=bellows_types.uint8_t(142))
    )
    # Absence on a later packet leaves the old individual fields in zigpy.
    packet.packet_received(ZigbeePacket())
    assert module.zha_row(gateway)["rssi_dbm"] == (-68, -68)
    print("PASS: native Zigbee packet cache for 256 LQI-only and 256 paired inputs")
    assert "is_coordinator" not in vars(device)
    for code in range(8):
        descriptor, remaining = NodeDescriptor.deserialize(bytes([code]) + bytes(12))
        assert not remaining and type(descriptor.logical_type) is LogicalType
        packet.node_desc = descriptor
        row = module.zha_row(gateway)
        if code == 0:
            assert (
                row["state"] == "no_data" and "rssi_dbm" not in row and "lqi" not in row
            )
        else:
            assert row["rssi_dbm"] == (-68, -68) and row["lqi"] == (142, 142)
        if code in (1, 2):
            assert row["device_roles"] == {
                "routers": int(code == 1),
                "end_devices": int(code == 2),
                "unknown": 0,
            }
        else:
            assert "device_roles" not in row
        assert "is_coordinator" not in vars(device)
    packet.node_desc = NodeDescriptor(logical_type=LogicalType.Router)
    print("PASS: all eight Zigbee descriptor codes without caching coordinator status")


def check_otbr_states(hass, module, router):
    """Use Core's enum and real registry without setting up a border router."""
    states = config_entries.ConfigEntryState
    expected = {
        states.NOT_LOADED: "not_loaded",
        states.SETUP_IN_PROGRESS: "setup_in_progress",
        states.UNLOAD_IN_PROGRESS: "unload_in_progress",
        states.SETUP_RETRY: "setup_retry",
        states.SETUP_ERROR: "setup_error",
        states.MIGRATION_ERROR: "migration_error",
        states.FAILED_UNLOAD: "failed_unload",
    }
    assert set(states) == {states.LOADED, *expected}
    cache = module.MeshCache(hass)
    registry = hass.config_entries._entries
    del registry[router.entry_id]
    try:
        for index, (state, key) in enumerate(expected.items()):
            entry = seeded_entry(hass, "otbr", None, state=state)
            try:
                at = index * 30
                cache.refresh(at=1800000000 + at, steady=at)
                [row] = [
                    row for row in cache.rows(at) if row["family"] == "thread_router"
                ]
                assert row["state"] == "not_loaded" and row["entry_states"] == (
                    (key, 1),
                )
                assert "routers" not in row and entry.entry_id not in str(row)
            finally:
                del registry[entry.entry_id]
    finally:
        registry[router.entry_id] = router
    cache.refresh(at=1800000240, steady=240)
    [row] = [row for row in cache.rows(240) if row["family"] == "thread_router"]
    assert (
        row["state"] == "loaded" and row["routers"] == 1 and "entry_states" not in row
    )
    print(
        "PASS: native OTBR lifecycle for eight Core entry states without a router connection"
    )


def check_driver_startup(hass, entry, client, module):
    """A missing node is local to one device. A missing driver affects the entry."""
    registry = dr.async_get(hass)
    home = client.driver.controller.home_id
    missing, root = (
        registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("zwave_js", f"{home}-{node_id}")},
        )
        for node_id in (2, 1)
    )
    devices = [missing]
    devices.extend(
        SimpleNamespace(
            id=f"gone-{i}",
            config_entry_id=entry.entry_id,
            via_device_id=None,
            disabled_by=None,
        )
        for i in range(module.MAX_NODES - 1)
    )
    devices.append(root)
    with (
        patch.object(dr, "async_entries_for_config_entry", return_value=devices),
        patch.object(
            zwave_helpers,
            "async_get_node_from_device_id",
            wraps=zwave_helpers.async_get_node_from_device_id,
        ) as resolve,
    ):
        with patch.object(client, "driver", None):
            [row] = module._read_zwave(module._MeshCheck(hass, {}), [entry])
            assert resolve.call_count == 1, resolve.call_count
            assert row["state"] == "unavailable" and row["driver_not_ready"] is True
            assert not {"cache_limit", "server_connected", "rx"} & row.keys()
        devices[:] = [missing, root]
        resolve.reset_mock()
        assert module._zwave_client(hass, entry) == (client, None)
        assert [call.args[1] for call in resolve.call_args_list] == [
            missing.id,
            root.id,
        ]
    print("PASS: one lookup while Z-Wave starts and recovery past a missing node")


async def check_models(hass, entries, module):
    """Probe only the native caches already constructed in this harness."""
    zha, zwave, matter, router = entries
    gateway = hass.data[DATA_ZHA].gateway_proxy.gateway
    [device] = gateway.devices.values()
    packet = device._zigpy_device
    packet.rssi, packet.lqi = None, None
    assert module.zha_row(gateway)["state"] == "no_data"
    packet.rssi, packet.lqi = -90, 0
    assert module.zha_row(gateway)["lqi"] == (0, 0)
    packet.rssi, packet.lqi = None, None
    check_zigbee(gateway, device, module)
    client = zwave.runtime_data.client
    driver = client.driver
    controller = driver.controller
    assert module._zwave_client(hass, zwave) == (client, None)
    with patch.object(controller.own_node, "is_controller_node", False):
        assert module._zwave_client(hass, zwave) == (None, None)
    check_driver_startup(hass, zwave, client, module)
    registry = dr.async_get(hass)
    root = registry.async_get_or_create(
        config_entry_id=zwave.entry_id,
        identifiers={("zwave_js", f"{controller.home_id}-1")},
    )
    linked = registry.async_get_or_create(
        config_entry_id=zwave.entry_id,
        identifiers={("zwave_js", f"{controller.home_id}-3")},
        via_device_id=root.id,
    )
    disabled = SimpleNamespace(disabled_by="user")
    # The controller falls just outside the allotted registry walk.
    devices = [disabled] * (module.MAX_NODES - 1) + [linked, root]
    with patch.object(dr, "async_entries_for_config_entry", return_value=devices):
        assert module._zwave_client(hass, zwave) == (client, None)
        devices[-2] = disabled
        assert module._zwave_client(hass, zwave) == (None, "devices")
    print("PASS: Z-Wave controller link at the device limit")
    with patch.object(
        dr,
        "async_entries_for_config_entry",
        return_value=[disabled] * (module.MAX_NODES + 1),
    ):
        (row,) = module._read_zwave(module._MeshCheck(hass, {}), [zwave])
        assert row["state"] == "partial" and row["cache_limit"] == "devices"
    assert module._zwave_client(hass, zwave) == (client, None)
    print("PASS: Z-Wave controller identity, driver loss, registry limit and recovery")
    original = controller.data
    try:
        assert controller.supports_long_range is True
        assert (
            controller.max_payload_size == 46 and controller.max_payload_size_lr == 150
        )
        for code in range(256):
            controller.update(
                {
                    "supportsLongRange": True,
                    "longRangeChannel": code,
                    "supportsLongRangeAutoChannelSelection": True,
                }
            )
            row = module.zwave_row(controller, 1)
            assert row["state"] == "no_data" and "tx" not in row
            assert row["controller_info"].get("channel") == (
                code if code in (0, 1, 2, 255) else None
            )
        controller.update({"supportsLongRange": False})
        assert module.zwave_row(controller, 1)["controller_info"] == {
            "long_range": False
        }
        controller.update({})
        assert "controller_info" not in module.zwave_row(controller, 1)
        print(
            "PASS: native Z-Wave controller cache across 256 Long Range codes and replacement"
        )
        # A failed model update replaces the raw map before constructing statistics.
        try:
            controller.update({"statistics": {"messagesRX": 99}})
        except KeyError:
            pass
        else:
            raise AssertionError("Unexpected statistics contract")
        assert module.zwave_row(controller, 1)["state"] == "no_data", (
            "stale typed counters"
        )
        # Exercise the native event path after a rejected replacement.
        # A two-channel update must drop older channels 2 and 3.
        raw = original["statistics"]
        for n in range(-128, 128):
            update = {
                **raw,
                "backgroundRSSI": {
                    "channel0": {"current": n, "average": -89},
                    "channel1": {"current": 127, "average": 0},
                    "timestamp": 1800000000000,
                },
            }
            controller.handle_statistics_updated(
                SimpleNamespace(data={"statistics": update})
            )
            sample = module.zwave_row(controller, 1)
            assert sample["background_updated_ms"] == 1800000000000
            if n <= 124:
                assert sample["background_dbm"] == ((0, n),)
                assert sample["background_average_dbm"] == ((0, -89),)
                assert sample["background_status"] == ((1, "unavailable"),)
            else:
                assert (
                    "background_dbm" not in sample
                    and "background_average_dbm" not in sample
                )
                assert sample["background_status"] == (
                    (0, ("no_signal", "saturated", "unavailable")[n - 125]),
                    (1, "unavailable"),
                )
        print("PASS: native Z-Wave statistics events across all 256 signed RSSI codes")
        controller.update({})
        assert module.zwave_row(controller, 1)["state"] == "no_data"
        controller.update({"statistics": {**original["statistics"], "messagesTX": 0}})
        row = module.zwave_row(controller, 1)
        assert row["tx"] == row["rx"] == 0 and "delta" not in row
    finally:
        controller.update(original)

    now = datetime.now(UTC)

    def read(attrs, available):
        node = matter_node(1, now, available, attrs)
        return module.matter_rows([node])

    await hass.async_add_executor_job(
        replay,
        read,
        lambda rows: module.matter_rows(
            matter_node(i, now, available, attrs)
            for i, (attrs, available) in enumerate(rows, 1)
        ),
    )
    print("PASS: combined Matter node counts for all 137 Core fixtures")
    print(
        "PASS: five Wi-Fi signal ranges by channel across all three Matter projections"
    )
    print(
        "PASS: native Matter replay of 52 baseline, 53 version and 58 role profiles from 137 Core fixtures"
    )
    # The client can retain endpoint objects after their attributes disappear.
    # Only current paths may supply values, even during bridge churn.
    many = {f"{ep}/29/0": [{"0": 256, "1": 1}] for ep in range(1, 33)}
    many["32/54/4"] = -62
    changing = matter_node(5, now, True, many)
    for attrs, expected in (({}, None), ({"32/54/4": -71}, (-71, -71))):
        changing.update(matter_node(5, now, True, attrs).node_data)
        assert len(changing.endpoints) == 33
        [current] = module.matter_rows([changing])
        assert current.get("rssi_dbm") == expected
        assert current["state"] == ("no_data" if expected is None else "reported")
    print("PASS: Matter 33-endpoint cache withdrawal and replacement")
    check = module._MeshCheck(hass, {})
    client = matter.runtime_data.adapter.matter_client
    original_nodes = client._nodes

    class Oversized(dict):
        def values(self):
            raise AssertionError("Over-budget node collection traversed")

    try:
        client._nodes = Oversized.fromkeys(range(module.MAX_NODES + 1))
        [row] = module._read_matter(check, [matter])
        assert row["state"] == "partial" and row["cache_limit"] == "nodes"
        client._nodes = None
        [row] = module._read_matter(check, [matter])
        assert row["state"] == "unavailable"
        assert "outage_revision" in row
        client._nodes = {
            **original_nodes,
            5: SimpleNamespace(
                available=True, endpoints=None, node_data=SimpleNamespace(attributes={})
            ),
        }
        [unreadable] = module._read_matter(check, [matter])
        assert unreadable["state"] == "unavailable" and "outage_revision" in unreadable
        assert "channel_rssi_dbm" not in unreadable
    finally:
        client._nodes = original_nodes

    attributes = original_nodes[1].node_data.attributes
    for code, expected in ((5, ((5, 1),)), (None, None), (True, None), (2, ((2, 1),))):
        attributes["0/53/1"] = code
        thread = next(module._read_matter(check, [matter]))
        assert thread.get("thread_roles") == expected and thread["channels"] == (20,)
    for value, expected in ((0, (0, 0)), (None, None), (True, None), (12, (12, 12))):
        attributes["0/53/36"] = value
        thread = next(module._read_matter(check, [matter]))
        assert thread.get("cca_errors") == expected and "delta" not in thread

    check_otbr_states(hass, module, router)
    assert module._read_otbr(check, [router]) == (
        {"family": "thread_router", "state": "loaded", "routers": 1},
    )
    assert zha.state is config_entries.ConfigEntryState.LOADED
    print(
        "PASS: native Z-Wave replacement, Matter limits, missing fields and counter resets"
    )


async def check_cache_loss(hass, session, admin, ids, runtime, module):
    """Lose two caches in one pass without losing the other controller."""
    first = hass.config_entries.async_loaded_entries("zwave_js")[0].runtime_data.client
    [server] = hass.config_entries.async_loaded_entries("matter")
    matter = server.runtime_data.adapter.matter_client
    second = seed_zwave(hass, session)
    cache = runtime.mesh = module.MeshCache(hass)
    start = time.monotonic() - 2 * module.CHECK_INTERVAL

    async def read(step):
        elapsed = step * module.CHECK_INTERVAL
        cache.refresh(at=1800000000 + elapsed, steady=start + elapsed)
        data = await ws_call(admin, next(ids), f"{DOMAIN}/snapshot", view="summary")
        assert "private detail" not in json.dumps(data)
        rows = [r for r in data["receiver_paths"]["rows"] if r["kind"] == "mesh_cache"]
        assert any(
            r["family"] == "thread_router" and r["state"] == "loaded" for r in rows
        )
        controllers = {r["source"]: r for r in rows if r["family"] == "zwave"}
        assert controllers["Controller 2"]["background_dbm"] == [[0, -95]]
        return (
            controllers["Controller 1"],
            [r for r in rows if r["family"].startswith("matter")],
            data["mesh_history"],
        )

    try:
        with patch.object(first, "driver", None):
            starting, _, _ = await read(0)
            assert starting["driver_not_ready"] is True
            assert "server_connected" not in starting
        cache = runtime.mesh = module.MeshCache(hass)
        before, original, _ = await read(0)
        assert "driver_not_ready" not in before
        assert before["rx"] == 0 and len(original) == 3

        class Socket:
            closed = False

        socket = Socket()
        with (
            patch.object(first, "_client", proxy(socket)),
            patch.object(
                matter, "get_nodes", side_effect=ConnectionResetError("private detail")
            ),
        ):
            del socket
            failed, [inventory], _ = await read(1)
            assert "driver_not_ready" not in failed
            assert inventory["node_list_unavailable"] is True
            for row in (failed, inventory):
                assert row["state"] == "unavailable"
                assert (
                    not {"rx", "background_dbm", "channels", "server_connected"}
                    & row.keys()
                )
        after, restored, history = await read(2)
        assert after["background_dbm"] == before["background_dbm"]
        assert len(restored) == 3 and all(r["state"] == "reported" for r in restored)
        assert history["zwave"] == [[0, "reported"], [1, "partial"], [2, "reported"]]
        assert history["matter"] == [
            [0, "reported"],
            [1, "unavailable"],
            [2, "reported"],
        ]
        print(
            "PASS: lost Z-Wave and Matter caches spared sibling readings and recovered"
        )
    finally:
        del hass.config_entries._entries[second.entry_id]
        runtime.mesh = module.MeshCache(hass)


async def check_matter_inventory(hass, client, admin, ids, runtime, module):
    """Verify an incomplete device list never turns into a clean empty report."""
    cache = runtime.mesh = module.MeshCache(hass)
    start = time.monotonic() - 2 * module.CHECK_INTERVAL

    async def read(step):
        elapsed = step * module.CHECK_INTERVAL
        cache.refresh(at=1800000002 + elapsed, steady=start + elapsed)
        result = await ws_call(admin, next(ids), f"{DOMAIN}/snapshot", view="summary")
        assert "outage_revision" not in json.dumps(result["mesh_history"])
        return [
            row
            for row in result["receiver_paths"]["rows"]
            if row.get("family", "").startswith("matter")
        ]

    with patch.object(client, "get_nodes", return_value=[]):
        [failed] = await read(0)
        assert failed["node_list_unavailable"] is True
        assert (
            failed["source"] == "Matter server 1" and failed["state"] == "unavailable"
        )
        assert (
            not {"channels", "server_connected", "rssi_dbm", "cache_limit"}
            & failed.keys()
        )
    # No panel request during a different symptom on the very same client.
    with patch.object(client._nodes[1], "endpoints", None):
        cache.refresh(
            at=1800000002 + module.CHECK_INTERVAL, steady=start + module.CHECK_INTERVAL
        )
        [middle] = [
            row
            for row in cache.rows(start + module.CHECK_INTERVAL)
            if row["family"] == "matter"
        ]
        assert (
            middle["state"] == "unavailable" and "node_list_unavailable" not in middle
        )
    with patch.object(client, "get_nodes", return_value=[]):
        [again] = await read(2)
    assert again["node_list_unavailable"] is True
    assert len({row["outage_revision"] for row in (failed, middle, again)}) == 3
    print(
        "PASS: an unseen Matter cache change retired the previous device list warning"
    )
    cache = runtime.mesh = module.MeshCache(hass)
    restored = await read(2)
    assert {row["family"] for row in restored} == {
        "matter_wifi",
        "matter_thread",
        "matter_ethernet",
    }
    assert all(
        row["state"] == "reported" and "node_list_unavailable" not in row
        for row in restored
    )
    print(
        "PASS: incomplete Matter list revealed no readings and recovered in the admin summary"
    )


async def check_mixed_matter(hass, session, admin, ids, runtime, module):
    """Keep simultaneous faults separate from working transports in a Core snapshot."""
    cache = seed_matter(hass, session)
    closed = seed_matter(hass, session)
    failed = seeded_entry(
        hass, "matter", None, state=config_entries.ConfigEntryState.SETUP_ERROR
    )
    client = cache.runtime_data.adapter.matter_client
    nodes = client._nodes
    socket = closed.runtime_data.adapter.matter_client.connection._ws_client

    async def read():
        runtime.mesh = module.MeshCache(hass)
        runtime.mesh.refresh(at=1800000002, steady=time.monotonic())
        data = await ws_call(admin, next(ids), f"{DOMAIN}/snapshot", view="summary")
        assert data["alarm"] is None
        rows = [
            row
            for row in data["receiver_paths"]["rows"]
            if row.get("family", "").startswith("matter")
        ]
        return rows, data["mesh_history"]["matter"]

    try:
        # Other server caches are inaccessible through Core's adapter helper.
        # Neither a broken nor a closed sibling may contribute observations.
        client._nodes = None
        socket.closed = True
        rows, history = await read()
        assert history == [[0, "partial"]]
        assert len(rows) == 4, rows
        assert all(
            (row["loaded"], row["eligible"]) == (3, 4)
            and row["entry_states"] == [["setup_error", 1]]
            for row in rows
        )
        good = [row for row in rows if row.get("source") == "Matter server 1"]
        transports = {"matter_wifi", "matter_thread", "matter_ethernet"}
        assert {row["family"] for row in good} == transports
        assert all(row["state"] == "reported" for row in good)
        [limited] = [row for row in rows if row["family"] == "matter"]
        assert limited["cache_limit"] == "first_server"
        assert limited["state"] == "partial"
        assert "server_connected" not in limited
        client._nodes = nodes
        socket.closed = False
        for extra in (cache, closed, failed):
            del hass.config_entries._entries[extra.entry_id]
        restored, history = await read()
        assert history == [[0, "reported"]]
        assert len(restored) == 3
        assert {r["family"] for r in restored} == transports
        assert all(r["state"] == "reported" and "coverage" not in r for r in restored)
        print(
            "PASS: Matter helper tracks only the first loaded adapter and reports partial coverage"
        )
    finally:
        client._nodes = nodes
        socket.closed = False
        for extra in (cache, closed, failed):
            if extra.entry_id in hass.config_entries._entries:
                del hass.config_entries._entries[extra.entry_id]
        runtime.mesh = module.MeshCache(hass)


async def check_reused_slots(hass, session, admin, ids, runtime, module):
    """Two disconnected servers can present identical rows at the same position."""
    primary = hass.config_entries.async_loaded_entries("matter")[0]
    adapter = primary.runtime_data.adapter
    original = adapter.matter_client
    later = seed_matter(hass, session)
    controller = seed_zwave(hass, session)
    extra = (later, controller)
    cache = runtime.mesh = module.MeshCache(hass)
    interval = module.CHECK_INTERVAL
    start = time.monotonic() - 2 * interval

    async def read(step, **selectors):
        elapsed = step * interval
        cache.refresh(at=1800000000 + elapsed, steady=start + elapsed)
        data = await ws_call(admin, next(ids), f"{DOMAIN}/snapshot", **selectors)
        encoded = json.dumps(data)
        assert all(entry.entry_id not in encoded for entry in extra)
        assert "outage_revision" not in json.dumps(data["mesh_history"])
        warnings = {}
        for row in data["receiver_paths"]["rows"]:
            if row.get("server_connected") is False:
                marker = row["outage_revision"]
                assert len(marker) == 16 and int(marker, 16) >= 0
                warnings[row["source"]] = marker
            else:
                assert "outage_revision" not in row
        return warnings

    try:
        for entry in (primary, later):
            entry.runtime_data.adapter.matter_client.connection._ws_client.closed = True
        controller.runtime_data.client._client.closed = True
        first = await read(0)
        assert set(first) == {"Controller 2", "Matter server 1"}
        assert len(set(first.values())) == 2
        assert await read(0, view="summary") == first
        assert await read(1, view="power") == first
        adapter.matter_client = later.runtime_data.adapter.matter_client
        changed = await read(2, view="survey")
        assert set(changed) == {"Controller 2", "Matter server 1"}
        assert changed["Controller 2"] == first["Controller 2"]
        assert changed["Matter server 1"] not in first.values()
        assert await read(2, view="summary") == changed
        print(
            "PASS: reused Matter warning number and unchanged Z-Wave warning across views"
        )
    finally:
        adapter.matter_client = original
        original.connection._ws_client.closed = False
        for entry in extra:
            if entry.entry_id in hass.config_entries._entries:
                del hass.config_entries._entries[entry.entry_id]
        runtime.mesh = module.MeshCache(hass)


def check_versions():
    for package, expected in (
        ("zha", "2.5.2"),
        ("zigpy", "2.5.2"),
        ("bellows", "1.3.0"),
        ("zigpy-deconz", "1.1.2"),
        ("zigpy-znp", "1.1.2"),
        ("zwave-js-server-python", "0.75.0"),
        ("matter-python-client", "1.6.1"),
    ):
        assert version(package) == expected, (package, version(package))


async def exercise(hass):
    await hass.async_start()
    async with ClientSession() as client:
        fixture_entries = [
            seed_zha(hass),
            seed_zwave(hass, client),
            seed_matter(hass, client),
            seeded_entry(hass, "otbr", None),
        ]
        try:
            flow = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_USER}
            )
            opts = {
                "use_bluetooth": False,
                "use_local_wifi": False,
                "use_ha_signal_strength": False,
            }
            created = await hass.config_entries.flow.async_configure(
                flow["flow_id"], opts
            )
            assert created["type"] == "create_entry"
            entry = created["result"]
            assert entry.state is config_entries.ConfigEntryState.LOADED
            from custom_components.spectrum_observatory import (
                mesh_observations as module,
            )

            await check_models(hass, fixture_entries, module)
            async with await login_ws(client, hass, GROUP_ID_ADMIN) as admin:
                # Core makes the first account the owner irrespective of its group.
                async with await login_ws(client, hass, GROUP_ID_USER) as ordinary:
                    await ws_call(
                        ordinary, 1, f"{DOMAIN}/snapshot", error="unauthorized"
                    )
                ids = count(1)
                snapshot = await ws_call(admin, next(ids), f"{DOMAIN}/snapshot")
                rows = {
                    row["family"]: row
                    for row in snapshot["receiver_paths"]["rows"]
                    if row["kind"] == "mesh_cache"
                }
                assert snapshot["mesh_history"] == {
                    "at": [rows["zigbee"]["at"]],
                    "zigbee": [[0, "reported"]],
                    "zwave": [[0, "reported"]],
                    "matter": [[0, "reported"]],
                    "thread_router": [[0, "loaded"]],
                }
                assert set(rows) == {
                    "zigbee",
                    "zwave",
                    "matter_thread",
                    "matter_wifi",
                    "matter_ethernet",
                    "thread_router",
                }, rows
                assert all(row["basis"] == "cache_check" for row in rows.values())
                assert rows["zigbee"]["lqi"] == [142, 142] and rows["zigbee"][
                    "rssi_dbm"
                ] == [-68, -68]
                assert "device_roles" not in rows["zigbee"]
                assert rows["zigbee"]["network_channel"] == 15
                assert rows["zigbee"]["tx_power_dbm"] == 0
                assert (
                    rows["zigbee"]["rssi_reports"] == rows["zigbee"]["lqi_reports"] == 1
                )
                assert rows["zwave"]["rx"] == 0 and rows["zwave"]["dropped_tx"] == 3
                assert rows["zwave"]["controller_info"] == {
                    "long_range": True,
                    "channel": 255,
                    "auto_channel": True,
                    "max_tx_dbm": 12.3,
                    "lr_bytes": 150,
                    "explorer_bytes": 46,
                }
                assert rows["zwave"]["background_dbm"] == [[0, -95]]
                assert rows["zwave"]["background_average_dbm"] == [[0, -96]]
                assert rows["zwave"]["background_updated_ms"] == 1800000000000
                assert rows["zwave"]["background_status"] == [
                    [1, "unavailable"],
                    [2, "saturated"],
                    [3, "no_signal"],
                ]
                assert [
                    rows["zwave"][key]
                    for key in (
                        "nak",
                        "can",
                        "timeout_ack",
                        "timeout_response",
                        "timeout_callback",
                    )
                ] == [1, 2, 3, 4, 5]
                assert rows["matter_thread"]["channels"] == [20] and rows[
                    "matter_thread"
                ]["cca_errors"] == [12, 12]
                assert rows["matter_thread"]["thread_roles"] == [[2, 1]]
                assert rows["matter_thread"]["busy_errors"] == [0, 0]
                assert rows["matter_thread"]["fcs_errors"] == [3, 3]
                assert rows["matter_wifi"]["channels"] == [1, 6]
                assert rows["matter_wifi"]["channel_nodes"] == [[1, 1], [6, 1]]
                assert rows["matter_wifi"]["channel_rssi_dbm"] == [[6, 1, -57, -57]]
                assert "channel_rssi_dbm" not in rows["matter_thread"]
                assert "channel_rssi_dbm" not in json.dumps(snapshot["mesh_history"])
                print(
                    "PASS: Matter endpoint signal stays on its own Wi-Fi channel in Core"
                )
                print("PASS: Matter channel counts across bridge endpoints")
                assert rows["matter_wifi"]["wifi_versions"] == [[5, 1]]
                assert rows["matter_wifi"]["beacons_lost"] == [0, 0]
                assert rows["matter_wifi"]["beacons_received"] == [7, 7]
                assert rows["matter_wifi"]["rssi_dbm"] == [-57, -57]
                assert rows["matter_ethernet"]["wired_reports"] == 1
                for family, metrics in (
                    (
                        "matter_wifi",
                        ("channel", "rssi", "beacons_lost", "beacons_received"),
                    ),
                    ("matter_thread", ("channel", "cca", "busy", "fcs")),
                ):
                    assert all(rows[family][f"{key}_reports"] == 1 for key in metrics)
                assert (
                    rows["thread_router"]["state"] == "loaded"
                    and rows["thread_router"]["routers"] == 1
                )
                assert "fixture-private-zigbee-id" not in json.dumps(snapshot)
                assert (
                    not snapshot["alarm"]
                    and snapshot["power"] is None
                    and snapshot["radio_sources"] == []
                )
                print(
                    "PASS: real Core published private Zigbee, Z-Wave, Matter and Thread cache routes without RF or device commands"
                )
                # Invalidate the prior check without waiting for TTL or changing
                # any real companion, host clock or hardware state.
                cache = entry.runtime_data.mesh
                cache._epoch -= 1
                for view in ({}, {"view": "summary"}):
                    resumed = await ws_call(
                        admin, next(ids), f"{DOMAIN}/snapshot", **view
                    )
                    assert "mesh_history" not in resumed
                    stale = [
                        row
                        for row in resumed["receiver_paths"]["rows"]
                        if row["kind"] == "mesh_cache"
                    ]
                    assert stale == [
                        {
                            "kind": "mesh_cache",
                            "scope": "ha_mesh",
                            "source": None,
                            "state": "stale",
                            "family": family,
                            "at": None,
                            "basis": None,
                        }
                        for family in ("zigbee", "zwave", "matter", "thread_router")
                    ], stale
                cache._checked -= module.CHECK_INTERVAL
                cache.refresh(at=time.time(), steady=time.monotonic())
                recovered = await ws_call(
                    admin, next(ids), f"{DOMAIN}/snapshot", view="summary"
                )
                assert len(recovered["mesh_history"]["at"]) == 1
                [zigbee] = [
                    row
                    for row in recovered["receiver_paths"]["rows"]
                    if row.get("family") == "zigbee"
                ]
                assert zigbee["device_roles"] == {
                    "routers": 1,
                    "end_devices": 0,
                    "unknown": 0,
                }
                assert {
                    r["family"]: r["state"]
                    for r in recovered["receiver_paths"]["rows"]
                    if r["kind"] == "mesh_cache"
                } == {f: r["state"] for f, r in rows.items()}
                print(
                    "PASS: simulated mesh resume cleared all cached detail and history before a new check"
                )
                for domain, affected in (
                    ("zha", {"zigbee"}),
                    ("zwave_js", {"zwave"}),
                    ("matter", {"matter_thread", "matter_wifi", "matter_ethernet"}),
                    ("otbr", {"thread_router"}),
                ):
                    sibling = seeded_entry(
                        hass,
                        domain,
                        None,
                        state=config_entries.ConfigEntryState.SETUP_RETRY,
                    )
                    try:
                        runtime = entry.runtime_data
                        runtime.mesh = type(runtime.mesh)(hass)
                        runtime.mesh.refresh(at=1800000000, steady=time.monotonic())
                        mixed = await ws_call(
                            admin, next(ids), f"{DOMAIN}/snapshot", view="summary"
                        )
                        family = {
                            "zha": "zigbee",
                            "zwave_js": "zwave",
                            "matter": "matter",
                            "otbr": "thread_router",
                        }[domain]
                        assert mixed["mesh_history"][family] == [[0, "partial"]]
                        assert mixed["alarm"] is None
                        partial = [
                            row
                            for row in mixed["receiver_paths"]["rows"]
                            if row.get("coverage") == "partial"
                        ]
                        assert {row["family"] for row in partial} == affected, partial
                        assert all(
                            (row["loaded"], row["eligible"]) == (1, 2)
                            and row["entry_states"] == [["setup_retry", 1]]
                            and row["state"] == rows[row["family"]]["state"]
                            for row in partial
                        )
                    finally:
                        del hass.config_entries._entries[sibling.entry_id]
                    runtime.mesh = type(runtime.mesh)(hass)
                    runtime.mesh.refresh(at=1800000001, steady=time.monotonic())
                    restored = await ws_call(
                        admin, next(ids), f"{DOMAIN}/snapshot", view="summary"
                    )
                    assert not any(
                        row.get("coverage") or "entry_states" in row
                        for row in restored["receiver_paths"]["rows"]
                        if row["kind"] == "mesh_cache"
                    )
                print(
                    "PASS: mixed companion coverage and recovery preserved loaded caches"
                )
                await check_mixed_matter(hass, client, admin, ids, runtime, module)
                await check_reused_slots(hass, client, admin, ids, runtime, module)
                await check_cache_loss(hass, client, admin, ids, runtime, module)
                matter_client = fixture_entries[2].runtime_data.adapter.matter_client
                zwave_client = fixture_entries[1].runtime_data.client
                sockets = (matter_client.connection._ws_client, zwave_client._client)
                try:
                    for connected in (False, True):
                        for socket in sockets:
                            socket.closed = not connected
                        assert matter_client.connection.connected is connected
                        assert zwave_client.connected is connected
                        runtime.mesh = module.MeshCache(hass)
                        runtime.mesh.refresh(at=1800000002, steady=time.monotonic())
                        checked = await ws_call(
                            admin, next(ids), f"{DOMAIN}/snapshot", view="summary"
                        )
                        servers = [
                            r
                            for r in checked["receiver_paths"]["rows"]
                            if r.get("source") in {"Matter server 1", "Controller 1"}
                        ]
                        if connected:
                            assert {r["family"] for r in servers} == {
                                "zwave",
                                "matter_thread",
                                "matter_wifi",
                                "matter_ethernet",
                            }
                            assert all(
                                r["state"] == "reported" and "server_connected" not in r
                                for r in servers
                            )
                        else:
                            assert {r["family"] for r in servers} == {"matter", "zwave"}
                            assert all(
                                r["state"] == "unavailable"
                                and r["server_connected"] is False
                                for r in servers
                            )
                            assert not any(
                                {
                                    "channels",
                                    "controller_info",
                                    "thread_roles",
                                    "wifi_versions",
                                    "channel_nodes",
                                    "channel_rssi_dbm",
                                    "rx",
                                    "rssi_dbm",
                                    "background_dbm",
                                }
                                & r.keys()
                                for r in servers
                            )
                    print(
                        "PASS: closed and restored Matter and Z-Wave server connections"
                    )
                finally:
                    for socket in sockets:
                        socket.closed = False
                await check_matter_inventory(
                    hass, matter_client, admin, ids, runtime, module
                )
                original = matter_client._nodes
                try:
                    matter_client._nodes = dict.fromkeys(range(module.MAX_NODES + 1))
                    runtime.mesh = module.MeshCache(hass)
                    runtime.mesh.refresh(at=1800000002, steady=time.monotonic())
                    limited = await ws_call(
                        admin, next(ids), f"{DOMAIN}/snapshot", view="summary"
                    )
                    assert limited["mesh_history"]["matter"] == [[0, "partial"]]
                    [skipped] = [
                        r
                        for r in limited["receiver_paths"]["rows"]
                        if r.get("family", "").startswith("matter")
                    ]
                    assert (
                        skipped["state"] == "partial"
                        and skipped["cache_limit"] == "nodes"
                    )
                    assert skipped["source"] == "Matter server 1"
                    assert "channels" not in skipped and "rssi_dbm" not in skipped
                    print("PASS: Matter cache limit reached the administrator summary")
                finally:
                    matter_client._nodes = original
                    runtime.mesh = module.MeshCache(hass)
                cfg = await hass.config_entries.options.async_init(entry.entry_id)
                disabled = await hass.config_entries.options.async_configure(
                    cfg["flow_id"], {**opts, "use_mesh_diagnostics": False}
                )
                assert disabled["type"] == "create_entry"
                await hass.async_block_till_done()
                assert (
                    entry.state is config_entries.ConfigEntryState.LOADED
                    and entry.runtime_data.mesh is None
                )
                snapshot = await ws_call(admin, next(ids), f"{DOMAIN}/snapshot")
                [row] = [
                    r
                    for r in snapshot["receiver_paths"]["rows"]
                    if r["kind"] == "mesh_cache"
                ]
                assert "mesh_history" not in snapshot
                assert row["state"] == "disabled" and row["basis"] is None
                print(
                    "PASS: saved mesh opt-out reloaded cleanly and hid all companion values"
                )
            assert await hass.config_entries.async_unload(entry.entry_id)
        finally:
            # Do not run companion unload hooks for synthetic entries never set up.
            for entry in fixture_entries:
                del hass.config_entries._entries[entry.entry_id]
            hass.data.pop(DATA_ZHA, None)


async def main(config):
    (config / "configuration.yaml").write_text(
        "homeassistant:\n  name: Isolated mesh test\nhttp:\n  server_host: 127.0.0.1\nfrontend:\n",
        encoding="utf-8",
    )
    shutil.copytree(SRC / COMPONENT, config / COMPONENT)
    assert (config / COMPONENT / "manifest.json").is_file()
    hass = await async_setup_hass(RuntimeConfig(config_dir=str(config), skip_pip=True))
    assert hass is not None
    try:
        await exercise(hass)
    finally:
        await hass.async_stop(force=True)


async def run_fixture():
    temporary = tempfile.TemporaryDirectory(dir="/tmp", prefix="spectrum-mesh-test-")
    try:
        await main(Path(temporary.name))
    finally:
        await asyncio.to_thread(temporary.cleanup)


if __name__ == "__main__":
    require_core()
    check_versions()
    asyncio.run(run_fixture())
