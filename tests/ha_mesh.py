"""Isolated mesh entries and native cache models shared by Core rehearsals."""

from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import count
from types import SimpleNamespace

import bellows.types as bellows_types
from homeassistant import config_entries
from homeassistant.components.matter import MatterEntryData
from homeassistant.components.zha.const import DATA_ZHA
from homeassistant.components.zha.helpers import HAZHAData
from homeassistant.helpers import device_registry as dr
from matter_server.client.client import MatterClient
from matter_server.client.models.node import MatterNode
from matter_server.common.models import MatterNodeData
from zha.application.gateway import Gateway
from zha.zigbee.device import ZigbeeDevice
from zigpy.device import Device
from zigpy.state import State
from zigpy.types import EUI64, NWK, ZigbeePacket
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


def seed_zwave(hass, session, *, background_ms=1800000000000):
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
                    "timestamp": background_ms,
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


@contextmanager
def mixed_mesh(hass, session, *, background_ms):
    """Two controllers, ZHA and three Matter transports in a disposable registry."""
    domains = ("zha", "zwave_js", "matter", "otbr")
    assert DATA_ZHA not in hass.data
    assert not any(hass.config_entries.async_entries(domain) for domain in domains)
    entries = []
    registry = dr.async_get(hass)
    try:
        entries.append(seed_zha(hass))
        controller = seed_zwave(hass, session, background_ms=background_ms)
        entries.append(controller)
        entries.append(seed_zwave(hass, session, background_ms=background_ms))
        matter = seed_matter(hass, session)
        entries.append(matter)
        entries.append(seeded_entry(hass, "otbr", None))
        yield controller.runtime_data.client, matter.runtime_data.adapter.matter_client
    finally:
        for entry in reversed(entries):
            for device in list(
                dr.async_entries_for_config_entry(registry, entry.entry_id)
            ):
                assert device.config_entry_id == entry.entry_id
                registry.async_remove_device(device.id)
            del hass.config_entries._entries[entry.entry_id]
        hass.data.pop(DATA_ZHA, None)
