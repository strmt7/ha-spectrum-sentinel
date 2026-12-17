"""Bounded, anonymous views of companion integrations' existing caches.

These adapters never start a companion integration, subscribe to a device,
request RF statistics, or turn a cache check into a sample timestamp.
"""

from collections.abc import Mapping
from itertools import islice

CHECK_INTERVAL = 30
CHECK_TTL = 75
MAX_BRIDGES = 4
MAX_NODES = 256
MAX_ENDPOINTS = 16
MAX_COUNT = (1 << 53) - 1  # Exact integers on the sidebar wire.
_ACCESS_ERRORS = (
    AttributeError,
    ImportError,
    KeyError,
    RuntimeError,
    TypeError,
    ValueError,
)
_ZWAVE_COUNTERS = (
    ("messages_tx", "tx"),
    ("messages_rx", "rx"),
    ("messages_dropped_tx", "dropped_tx"),
    ("messages_dropped_rx", "dropped_rx"),
)

# MatterNodeData caches attributes as '<endpoint>/<cluster>/<attribute>'
# decimal paths. These are standard diagnostic-cluster attributes, not
# a heuristic based on a device name or the presence of Matter itself.
_THREAD_CHANNEL = "53/0"
_THREAD_CCA_ERRORS = "53/36"
_WIFI_RSSI = "54/4"
_ETHERNET_PACKETS_RX = "55/2"


def _row(family, state, **values):
    return {"family": family, "state": state, **values}


def _integer(value, low, high):
    return value if type(value) is int and low <= value <= high else None


def _range(result, name, values):
    if values:
        result[name] = (min(values), max(values))


def zha_row(gateway):
    """Only ZHA's cached last-hop values, not polling individual devices."""
    devices = gateway.devices
    if not isinstance(devices, Mapping):
        return _row("zigbee", "unavailable")
    if len(devices) > MAX_NODES:
        return _row("zigbee", "partial")
    rssi, lqi = [], []
    for device in devices.values():
        if getattr(device, "is_coordinator", None) is True:
            continue
        if (value := _integer(getattr(device, "rssi", None), -128, 0)) is not None:
            rssi.append(value)
        if (value := _integer(getattr(device, "lqi", None), 0, 255)) is not None:
            lqi.append(value)
    values = {}
    _range(values, "rssi_dbm", rssi)
    _range(values, "lqi", lqi)
    return _row("zigbee", "reported" if values else "no_data", **values)


def zwave_row(controller, slot):
    """Read the existing controller cache, including optional background RSSI."""
    source = f"Controller {slot}"
    # The client library constructs a default all-zero Statistics object before
    # the server provides data. A real zero report has an actual statistics map.
    if not isinstance(controller.data.get("statistics"), Mapping):
        return _row("zwave", "no_data", source=source)
    stats = controller.statistics
    values = {
        field: number
        for attr, field in _ZWAVE_COUNTERS
        if (number := _integer(getattr(stats, attr, None), 0, MAX_COUNT)) is not None
    }
    background = getattr(stats, "background_rssi", None)
    channels = tuple(
        (slot, number)
        for slot in range(4)
        if (
            number := _integer(
                getattr(getattr(background, f"channel_{slot}", None), "current", None),
                -128,
                0,
            )
        )
        is not None
    )
    if channels:
        values["background_dbm"] = channels
    return _row("zwave", "reported" if values else "no_data", source=source, **values)


def matter_rows(nodes):
    """Read selected cached values, never refresh attributes or topology."""
    records = tuple(islice(nodes, MAX_NODES + 1))
    if len(records) > MAX_NODES:
        return (_row("matter", "partial"),)
    thread_channels, wifi_rssi = set(), []
    cca_counters = []
    cca_reports = wired_reports = 0
    for node in records:
        if node.available is not True:
            continue
        endpoints = node.endpoints
        attributes = node.node_data.attributes
        if not isinstance(endpoints, Mapping) or not isinstance(attributes, Mapping):
            return (_row("matter", "unavailable"),)
        if len(endpoints) > MAX_ENDPOINTS:
            return (_row("matter", "partial"),)
        cca = wired = False
        for endpoint in endpoints:
            if _integer(endpoint, 0, 65534) is None:
                continue
            channel = _integer(attributes.get(f"{endpoint}/{_THREAD_CHANNEL}"), 11, 26)
            if channel is not None:
                thread_channels.add(channel)
            counter = _integer(
                attributes.get(f"{endpoint}/{_THREAD_CCA_ERRORS}"), 0, MAX_COUNT
            )
            if counter is not None:
                cca = True
                cca_counters.append(counter)
            rssi = _integer(attributes.get(f"{endpoint}/{_WIFI_RSSI}"), -128, 0)
            if rssi is not None:
                wifi_rssi.append(rssi)
            wired |= (
                _integer(
                    attributes.get(f"{endpoint}/{_ETHERNET_PACKETS_RX}"), 0, MAX_COUNT
                )
                is not None
            )
        cca_reports += cca
        wired_reports += wired
    rows = []
    if thread_channels or cca_reports:
        thread = _row(
            "matter_thread",
            "reported",
            channels=tuple(sorted(thread_channels)),
            cca_reports=cca_reports,
        )
        _range(thread, "cca_errors", cca_counters)
        rows.append(thread)
    if wifi_rssi:
        rows.append(
            _row("matter_wifi", "reported", rssi_dbm=(min(wifi_rssi), max(wifi_rssi)))
        )
    if wired_reports:
        rows.append(_row("matter_ethernet", "reported", wired_reports=wired_reports))
    return tuple(rows) or (_row("matter", "no_data"),)


def _read_zha(hass, entries):
    if len(entries) != 1:
        return (_row("zigbee", "partial"),)
    # A loaded ZHA integration already owns the gateway and these modules.
    from homeassistant.components.zha.const import DATA_ZHA
    from homeassistant.components.zha.helpers import get_zha_gateway

    if DATA_ZHA not in hass.data:
        return (_row("zigbee", "unavailable"),)
    return (zha_row(get_zha_gateway(hass)),)


def _read_zwave(_hass, entries):
    for slot, entry in enumerate(entries, 1):
        try:
            client = entry.runtime_data.client
            if client.connected is True and client.driver is not None:
                yield zwave_row(client.driver.controller, slot)
                continue
        except _ACCESS_ERRORS:
            pass  # A companion can be disconnected or replaced between checks.
        yield _row("zwave", "unavailable", source=f"Controller {slot}")


def _read_matter(_hass, entries):
    for slot, entry in enumerate(entries, 1):
        source = f"Matter server {slot}"
        try:
            client = entry.runtime_data.adapter.matter_client
            if client.connection.connected is True:
                yield from (
                    {**row, "source": source} for row in matter_rows(client.get_nodes())
                )
                continue
        except _ACCESS_ERRORS:
            pass
        yield _row("matter", "unavailable", source=source)


def _read_otbr(_hass, entries):
    # Config entry state is management visibility, not a router/radio probe.
    return (_row("thread_router", "loaded", routers=len(entries)),)


_PROVIDERS = (
    ("zha", "zigbee", _read_zha),
    ("zwave_js", "zwave", _read_zwave),
    ("matter", "matter", _read_matter),
    ("otbr", "thread_router", _read_otbr),
)


class MeshCache:
    """Retain only the last bounded, read-only check, with monotonic expiry."""

    def __init__(self, hass):
        self._hass = hass
        self._checked = None
        self._rows = ()

    def _read(self, domain, family, provider):
        try:
            entries = self._hass.config_entries.async_entries(
                domain, include_ignore=False
            )
            if not entries:
                return (_row(family, "not_configured"),)
            # Bound the registry walk too. Disabled siblings consume no reader slots.
            if len(entries) > 2 * MAX_BRIDGES:
                return (_row(family, "partial"),)
            entries = [e for e in entries if getattr(e, "disabled_by", None) is None]
            if not entries:
                return (_row(family, "disabled"),)
            if len(entries) > MAX_BRIDGES:
                return (_row(family, "partial"),)
            loaded = [
                entry
                for entry in entries
                if getattr(entry.state, "value", entry.state) == "loaded"
            ]
            if not loaded:
                return (_row(family, "not_loaded"),)
            rows = tuple(provider(self._hass, loaded))
            if len(loaded) == len(entries):
                return rows
            # Counts describe the provider, even if Matter emits several transports.
            return tuple(
                {
                    **row,
                    "coverage": "partial",
                    "loaded": len(loaded),
                    "eligible": len(entries),
                }
                for row in rows
            )
        except _ACCESS_ERRORS:
            return (_row(family, "unavailable"),)

    def refresh(self, *, at, steady):
        if self._checked is not None and 0 <= steady - self._checked < CHECK_INTERVAL:
            return
        self._rows = tuple(
            {**row, "at": at} for args in _PROVIDERS for row in self._read(*args)
        )
        self._checked = steady

    def rows(self, steady):
        if self._checked is None:
            return (_row("mesh", "waiting"),)
        age = steady - self._checked
        if not 0 <= age < CHECK_TTL:
            return tuple(
                _row(r["family"], "stale", at=r["at"], check_age_s=max(0, age))
                for r in self._rows
            )
        return tuple({**row, "check_age_s": age} for row in self._rows)
