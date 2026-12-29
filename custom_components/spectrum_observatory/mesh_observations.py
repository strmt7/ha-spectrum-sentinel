"""Bounded, anonymous views of companion integrations' existing caches.

These adapters never start a companion integration, subscribe to a device,
request RF statistics, or turn a cache check into a sample timestamp.
"""

from collections import Counter, deque
from collections.abc import Mapping
from inspect import getattr_static
from itertools import islice
from secrets import token_hex
from typing import Literal, NamedTuple
from weakref import ReferenceType, ref

from . import observation_clock

CHECK_INTERVAL = 30
CHECK_TTL = 75
HISTORY_SECONDS = 20 * 60
HISTORY_LIMIT = HISTORY_SECONDS // CHECK_INTERVAL
MAX_BRIDGES = 4
MAX_NODES = 256
# Share the previous 256 x 16 endpoint allowance across each server.
MAX_SERVER_ENDPOINTS = 4096
# HA integration lifecycle only. Never copy a config entry reason or title.
ENTRY_STATES = (
    "setup_retry",
    "setup_error",
    "migration_error",
    "failed_unload",
    "setup_in_progress",
    "unload_in_progress",
    "not_loaded",
    "unknown",
)
MAX_COUNT = (1 << 53) - 1  # Exact integers on the sidebar wire.
_ACCESS_ERRORS = (
    AttributeError,
    ConnectionError,
    ImportError,
    IndexError,
    KeyError,
    ReferenceError,
    RuntimeError,
    TimeoutError,
    TypeError,
    ValueError,
)
_ZWAVE_COUNTERS = (
    ("messages_tx", "tx"),
    ("messages_rx", "rx"),
    ("messages_dropped_tx", "dropped_tx"),
    ("messages_dropped_rx", "dropped_rx"),
    ("nak", "nak"),
    ("can", "can"),
    ("timeout_ack", "timeout_ack"),
    ("timeout_response", "timeout_response"),
    ("timeout_callback", "timeout_callback"),
)
_ZWAVE_RSSI_STATUS = {125: "no_signal", 126: "saturated", 127: "unavailable"}

# MatterNodeData caches attributes as '<endpoint>/<cluster>/<attribute>'
# decimal paths. These are standard diagnostic-cluster attributes, not
# a heuristic based on a device name or the presence of Matter itself.
_THREAD_CHANNEL = "53/0"
_THREAD_ROLE = "53/1"
_UINT32 = (1 << 32) - 1
_WIFI_VERSION = "54/2"
_WIFI_CHANNEL = "54/3"
_WIFI_RSSI = "54/4"
MAX_MATTER_CHANNELS = 16
_THREAD_RANGES = (
    ("53/36", "cca_errors", "cca_reports", 0, _UINT32),
    ("53/38", "busy_errors", "busy_reports", 0, _UINT32),
    ("53/54", "fcs_errors", "fcs_reports", 0, _UINT32),
)
_WIFI_RANGES = (
    # Nullable unsigned counters reserve the all-ones value.
    ("54/5", "beacons_lost", "beacons_lost_reports", 0, _UINT32 - 1),
    ("54/6", "beacons_received", "beacons_received_reports", 0, _UINT32 - 1),
)
_ETHERNET_PACKETS_RX = "55/2"


def _row(family, state, **values):
    return {"family": family, "state": state, **values}


def _integer(value, low, high):
    return value if type(value) is int and low <= value <= high else None


def _range(result, name, values):
    if values:
        result[name] = (min(values), max(values))


def _zha_integer(value, low, high, *, signed, allow_unsigned=False):
    """Normalize only zigpy's exact packet types at the ZHA boundary."""
    if type(value) is int:
        return _integer(value, low, high)
    if type(value) is bool or not isinstance(value, int):
        return None
    # A loaded ZHA supplies zigpy. Avoid a dependency for other installations.
    try:
        from zigpy.types import int8s, uint8_t
    except ImportError:
        return None
    if type(value) is (int8s if signed else uint8_t) or (
        allow_unsigned and type(value) is uint8_t
    ):
        return _integer(int(value), low, high)
    return None


def _zha_settings(gateway):
    """Read cached configuration only, even when no device reports are present."""
    try:
        info = gateway.state.network_info
        channel = _zha_integer(getattr(info, "channel", None), 11, 26, signed=False)
        # Match zigpy's configuration range. Never reinterpret unsigned bytes
        # as negative dBm or use a channel mask in place of a channel.
        power = _zha_integer(
            getattr(info, "tx_power", None), -10, 20, signed=True, allow_unsigned=True
        )
    except _ACCESS_ERRORS:
        return {}
    values = {}
    if channel is not None:
        values["network_channel"] = channel
    if power is not None:
        values["tx_power_dbm"] = power
    return values


def _zha_role(device):
    """Read the current descriptor without filling ZHA's cached properties."""
    native = getattr(device, "device", None)
    if native is None:
        # Simple cache adapters may expose only the coordinator flag.
        return 0 if getattr_static(device, "is_coordinator", None) is True else None
    descriptor = getattr(native, "node_desc", None)
    code = getattr(descriptor, "logical_type", None)
    if type(code) is int:
        return _integer(code, 0, 2)
    if type(code) is bool or not isinstance(code, int):
        return None
    try:
        from zigpy.zdo.types import LogicalType
    except ImportError:
        return None
    return _integer(int(code), 0, 2) if type(code) is LogicalType else None


def zha_row(gateway):
    """Only ZHA's cached last-hop values, not polling individual devices."""
    devices = gateway.devices
    if not isinstance(devices, Mapping):
        return _row("zigbee", "unavailable")
    size = len(devices)
    if size > MAX_NODES:
        return _row("zigbee", "partial", cache_limit="nodes")
    rssi, lqi = [], []
    roles = {"routers": 0, "end_devices": 0, "unknown": 0}
    names = {1: "routers", 2: "end_devices"}
    seen = 0
    for device in islice(devices.values(), size + 1):
        seen += 1
        if seen > size:
            return _row("zigbee", "unavailable")
        role = _zha_role(device)
        if role == 0:
            continue
        signal = _zha_integer(getattr(device, "rssi", None), -128, 0, signed=True)
        quality = _zha_integer(getattr(device, "lqi", None), 0, 255, signed=False)
        if signal is None and quality is None:
            continue
        if signal is not None:
            rssi.append(signal)
        if quality is not None:
            lqi.append(quality)
        roles[names.get(role, "unknown")] += 1
    if seen != size:
        return _row("zigbee", "unavailable")
    values = {}
    if roles["routers"] or roles["end_devices"]:
        values["device_roles"] = roles
    _range(values, "rssi_dbm", rssi)
    _range(values, "lqi", lqi)
    if rssi:
        values["rssi_reports"] = len(rssi)
    if lqi:
        values["lqi_reports"] = len(lqi)
    return _row(
        "zigbee",
        "reported" if values else "no_data",
        **values,
        **_zha_settings(gateway),
    )


def zwave_controller_info(data):
    """Filter cached controller configuration independently of statistics."""
    info = {}
    explorer = _integer(data.get("explorer_bytes"), 1, 255)
    if explorer is not None:
        info["explorer_bytes"] = explorer
    support = data.get("long_range")
    if type(support) is bool:
        info["long_range"] = support
    if support is not True:
        return info
    auto = data.get("auto_channel")
    if type(auto) is bool:
        info["auto_channel"] = auto
    channel = _integer(data.get("channel"), 0, 255)
    if channel in (0, 1, 2) or (channel == 255 and auto is True):
        info["channel"] = channel
    power = data.get("max_tx_dbm")
    if (
        type(power) in (int, float)
        and -10 <= power <= 30
        and int(power * 10) / 10 == power
    ):
        info["max_tx_dbm"] = power
    limit = _integer(data.get("lr_bytes"), 1, 255)
    if limit is not None:
        info["lr_bytes"] = limit
    return info


def zwave_row(controller, slot):
    """Read the existing controller cache, including optional background RSSI."""
    source = f"Controller {slot}"
    # The client library constructs a default all-zero Statistics object before
    # the server provides data. A real zero report has an actual statistics map.
    data = controller.data
    raw = data.get("statistics")
    # Server schemas 35, 36 and 47 add these independently. The Python
    # client retains the original controller mapping, including schema 36.
    info = zwave_controller_info(
        {
            "long_range": data.get("supportsLongRange"),
            "auto_channel": data.get("supportsLongRangeAutoChannelSelection"),
            "channel": data.get("longRangeChannel"),
            "max_tx_dbm": data.get("maxLongRangePowerlevel"),
            "explorer_bytes": data.get("maxPayloadSize"),
            "lr_bytes": data.get("maxPayloadSizeLR"),
        }
    )
    metadata = {"controller_info": info} if info else {}
    if "statistics" not in data:
        return _row("zwave", "no_data", source=source, **metadata)
    if not isinstance(raw, Mapping) or not raw:
        return _row("zwave", "no_data", source=source)
    stats = controller.statistics
    # The client installs raw data before constructing the typed statistics.
    # A rejected update can leave the old model alongside a newer mapping.
    if getattr(stats, "data", None) is not raw:
        return _row("zwave", "no_data", source=source)
    values = {
        field: number
        for attr, field in _ZWAVE_COUNTERS
        if (number := _integer(getattr(stats, attr, None), 0, MAX_COUNT)) is not None
    }
    background = getattr(stats, "background_rssi", None)
    channels, averages, statuses = [], [], []
    for index in range(4):
        channel = getattr(background, f"channel_{index}", None)
        current = _integer(getattr(channel, "current", None), -128, 127)
        if current is None:
            continue
        if current in _ZWAVE_RSSI_STATUS:
            statuses.append((index, _ZWAVE_RSSI_STATUS[current]))
            continue
        channels.append((index, current))
        # The driver may substitute synthetic values for special RSSI codes.
        # Never show its estimate as a substitute for an invalid current sample.
        average = getattr(channel, "average", None)
        if type(average) in (int, float) and -128 <= average <= 124:
            averages.append((index, average))
    if channels:
        values["background_dbm"] = tuple(channels)
    if averages:
        values["background_average_dbm"] = tuple(averages)
    if statuses:
        values["background_status"] = tuple(statuses)
    if channels or statuses:
        # Accept only contemporary 13-digit Unix milliseconds from the driver.
        updated = _integer(getattr(background, "timestamp", None), 10**12, 10**13 - 1)
        if updated is not None:
            values["background_updated_ms"] = updated
    return _row(
        "zwave",
        "reported" if values else "no_data",
        source=source,
        **values,
        **metadata,
    )


def _extend_range(row, key, value):
    lower, upper = row.get(key, (value, value))
    row[key] = (min(lower, value), max(upper, value))


def _merge_ranges(row, fields, attributes, endpoint, contributed):
    """Retain every valid endpoint value but count each node once per field."""
    for path, key, counter, low, high in fields:
        value = _integer(attributes.get(f"{endpoint}/{path}"), low, high)
        if value is not None:
            _extend_range(row, key, value)
            contributed.add(counter)


def _channel_signal(groups, channel, rssi, node_index):
    """Keep only the lowest displayable channels, regardless of iteration order."""
    if channel not in groups and len(groups) == MAX_MATTER_CHANNELS:
        highest = max(groups)
        if channel > highest:
            return
        del groups[highest]
    # Each node's endpoints are contiguous. Only the first on this
    # channel increments its count, but all extend the observed range.
    last, count, low, high = groups.get(channel, (None, 0, rssi, rssi))
    groups[channel] = (
        node_index,
        count + (last != node_index),
        min(low, rssi),
        max(high, rssi),
    )


def _add_channels(row, counts):
    """Keep the original node total even if some channels are omitted."""
    channels = tuple(sorted(counts)[:MAX_MATTER_CHANNELS])
    row["channels"] = channels
    if len(channels) > 1:
        row["channel_nodes"] = tuple((ch, counts[ch]) for ch in channels)
    if len(counts) > MAX_MATTER_CHANNELS:
        row["channels_truncated"] = True


def matter_rows(nodes):
    """Read selected cached values, never refresh attributes or topology."""
    # The client already returns a new list. Only snapshot other iterables.
    records = nodes if type(nodes) is list else tuple(islice(nodes, MAX_NODES + 1))
    record_count = len(records)
    if record_count > MAX_NODES:
        return (_row("matter", "partial", cache_limit="nodes"),)
    # Check all sizes before walking any endpoint map. A large bridge can
    # use spare capacity without publishing a server-order-dependent subset.
    caches = []
    remaining = MAX_SERVER_ENDPOINTS
    for node in islice(records, record_count):
        if node.available is not True:
            continue
        endpoints = node.endpoints
        attributes = node.node_data.attributes
        if not isinstance(endpoints, Mapping) or not isinstance(attributes, Mapping):
            return (_row("matter", "unavailable"),)
        size = len(endpoints)
        remaining -= size
        if remaining < 0:
            return (_row("matter", "partial", cache_limit="endpoints"),)
        caches.append((endpoints, attributes, size))
    if len(records) != record_count:
        return (_row("matter", "unavailable"),)

    thread_channels, wifi_channels = Counter(), Counter()
    channel_signals = {}
    thread, wifi = {}, {}
    role_counts = [0] * 7  # RoutingRoleEnum, excluding unspecified (0)
    version_counts = [0] * 7  # WiFiVersionEnum a, b, g, n, ac, ax, ah
    wired_reports = 0
    for node_index, (endpoints, attributes, size) in enumerate(caches):
        thread_fields, wifi_fields = set(), set()
        node_thread, node_wifi = set(), set()
        roles = set()
        versions = set()
        wired = False
        seen = 0
        for endpoint in islice(endpoints, size + 1):
            seen += 1
            if seen > size:
                return (_row("matter", "unavailable"),)
            if _integer(endpoint, 0, 65534) is None:
                continue
            channel = _integer(attributes.get(f"{endpoint}/{_THREAD_CHANNEL}"), 11, 26)
            if channel is not None:
                node_thread.add(channel)
                thread_fields.add("channel_reports")
                role = _integer(attributes.get(f"{endpoint}/{_THREAD_ROLE}"), 1, 6)
                if role is not None:
                    roles.add(role)
            _merge_ranges(thread, _THREAD_RANGES, attributes, endpoint, thread_fields)
            _merge_ranges(wifi, _WIFI_RANGES, attributes, endpoint, wifi_fields)
            rssi = _integer(attributes.get(f"{endpoint}/{_WIFI_RSSI}"), -120, 0)
            if rssi is not None:
                _extend_range(wifi, "rssi_dbm", rssi)
                wifi_fields.add("rssi_reports")
            channel = _integer(attributes.get(f"{endpoint}/{_WIFI_CHANNEL}"), 1, 65534)
            if channel is not None:
                node_wifi.add(channel)
                wifi_fields.add("channel_reports")
                if rssi is not None:
                    _channel_signal(channel_signals, channel, rssi, node_index)
                # Some caches report a version alongside a null channel.
                # Never borrow a channel from another endpoint on the bridge.
                version = _integer(
                    attributes.get(f"{endpoint}/{_WIFI_VERSION}"),
                    0,
                    len(version_counts) - 1,
                )
                if version is not None:
                    versions.add(version)
            wired |= (
                _integer(
                    attributes.get(f"{endpoint}/{_ETHERNET_PACKETS_RX}"),
                    0,
                    (1 << 64) - 1,
                )
                is not None
            )
        if seen != size:
            return (_row("matter", "unavailable"),)
        for row, fields in ((thread, thread_fields), (wifi, wifi_fields)):
            for field in sorted(fields):
                row[field] = row.get(field, 0) + 1
        thread_channels.update(node_thread)
        wifi_channels.update(node_wifi)
        for role in roles:
            role_counts[role] += 1
        for version in versions:
            version_counts[version] += 1
        wired_reports += wired
    rows = []
    if thread_channels or thread:
        if any(role_counts):
            thread["thread_roles"] = tuple(
                (r, n) for r, n in enumerate(role_counts) if n
            )
        thread.setdefault("cca_reports", 0)
        _add_channels(thread, thread_channels)
        rows.append(_row("matter_thread", "reported", **thread))
    if wifi_channels:
        _add_channels(wifi, wifi_channels)
        if "rssi_dbm" in wifi:
            # Empty means both fields exist but no displayed channel has
            # a matching signal. Older snapshots omit this field entirely.
            wifi["channel_rssi_dbm"] = tuple(
                (ch, *channel_signals[ch][1:])
                for ch in wifi["channels"]
                if ch in channel_signals
            )
        if any(version_counts):
            wifi["wifi_versions"] = tuple(
                (v, n) for v, n in enumerate(version_counts) if n
            )
    if wifi:
        rows.append(_row("matter_wifi", "reported", **wifi))
    if wired_reports:
        rows.append(_row("matter_ethernet", "reported", wired_reports=wired_reports))
    return tuple(rows) or (_row("matter", "no_data"),)


def _read_zha(check, entries):
    if len(entries) != 1:
        return (_row("zigbee", "partial", cache_limit="gateways"),)
    # A loaded ZHA integration already owns the gateway and these modules.
    from homeassistant.components.zha.const import DATA_ZHA
    from homeassistant.components.zha.helpers import get_zha_gateway

    if DATA_ZHA not in check.hass.data:
        return (_row("zigbee", "unavailable"),)
    return (zha_row(get_zha_gateway(check.hass)),)


def _zwave_roots(registry, devices, entry_id):
    """Follow at most one controller link per enabled device, once per root."""
    seen = set()
    for device in islice(devices, MAX_NODES):
        if device.disabled_by is not None or device.config_entry_id != entry_id:
            continue
        root_id = device.via_device_id or device.id
        if root_id in seen:
            continue
        seen.add(root_id)
        if device.via_device_id is not None:
            # A large network can list the controller after the search limit.
            device = registry.async_get(
                root_id, include_child_devices=False, include_composite_devices=False
            )
            if (
                device is None
                or device.disabled_by is not None
                or device.config_entry_id != entry_id
                or device.via_device_id is not None
            ):
                continue
        yield device.id


def _zwave_client(
    hass, entry
) -> tuple[object | None, Literal["driver_not_ready", "devices"] | None]:
    """Resolve the controller via HA's device registry and Z-Wave helpers."""
    from homeassistant.components.zwave_js.helpers import (
        DriverNotReadyError,
        async_get_config_entry_from_node,
        async_get_node_from_device_id,
    )
    from homeassistant.helpers import device_registry as dr

    registry = dr.async_get(hass)
    devices = dr.async_entries_for_config_entry(registry, entry.entry_id)
    for device_id in _zwave_roots(registry, devices, entry.entry_id):
        try:
            node = async_get_node_from_device_id(hass, device_id)
            if (
                node.is_controller_node
                and async_get_config_entry_from_node(hass, node) is entry
                and node.client.driver.controller.own_node is node
            ):
                return node.client, None
        except DriverNotReadyError:
            # Every device of this entry shares the same missing driver.
            return None, "driver_not_ready"
        except (ValueError, KeyError, IndexError, StopIteration):
            # A device may have left the driver since registration.
            continue
    return None, "devices" if len(devices) > MAX_NODES else None


def _read_zwave(check, entries):
    for slot, entry in enumerate(entries, 1):
        source = f"Controller {slot}"
        client = None
        try:
            client, issue = _zwave_client(check.hass, entry)
            if issue == "driver_not_ready":
                yield check.warning("zwave", source, entry, client, symptom="driver")
                continue
            if issue == "devices":
                yield _row("zwave", "partial", source=source, cache_limit="devices")
                continue
            if client is not None:
                connected = client.connected
                if connected is False:
                    yield check.warning(
                        "zwave", source, entry, client, symptom="connection"
                    )
                    continue
                if connected is True and client.driver is not None:
                    yield zwave_row(client.driver.controller, slot)
                    continue
        except _ACCESS_ERRORS:
            pass
        yield check.warning("zwave", source, entry, client)


def _matter_client(hass):
    """Core exposes the first loaded Matter adapter only."""
    from homeassistant.components.matter.helpers import get_matter

    return get_matter(hass).matter_client


def _matter_cache_rows(client):
    """Preflight the copy made by matter-python-client 1.6.1 get_nodes()."""
    # Never invoke a descriptor if the client changes its cache interface.
    try:
        nodes = getattr_static(client, "_nodes", None)
        if not isinstance(nodes, Mapping):
            return None
        size = len(nodes)
        if size > MAX_NODES:
            return (_row("matter", "partial", cache_limit="nodes"),)
        records = client.get_nodes()
        if type(records) is not list or len(records) != size or len(nodes) != size:
            return None
    except _ACCESS_ERRORS:
        return None
    return matter_rows(records)


def _read_matter(check, entries):
    if len(entries) > 1:
        yield _row("matter", "partial", cache_limit="first_server")
    entry = entries[0]
    source = "Matter server 1"
    client = None
    try:
        client = _matter_client(check.hass)
        connected = client.connection.connected
        if connected is False:
            yield check.warning("matter", source, entry, client, symptom="connection")
            return
        if connected is True:
            rows = _matter_cache_rows(client)
            if rows is None:
                yield check.warning(
                    "matter", source, entry, client, symptom="inventory"
                )
                return
            for row in rows:
                if row["state"] == "unavailable":
                    yield check.warning("matter", source, entry, client)
                else:
                    yield {**row, "source": source}
            return
    except _ACCESS_ERRORS:
        # get_matter can lose its only entry during unloading.
        pass
    yield check.warning("matter", source, entry, client)


def _read_otbr(_check, entries):
    # Config entry state is management visibility, not a router/radio probe.
    return (_row("thread_router", "loaded", routers=len(entries)),)


_PROVIDERS = (
    ("zha", "zigbee", _read_zha),
    ("zwave_js", "zwave", _read_zwave),
    ("matter", "matter", _read_matter),
    ("otbr", "thread_router", _read_otbr),
)


def _availability(rows):
    """Fold one provider check across bridges, never across sample times."""
    if len(rows) == 1 and not rows[0].get("coverage"):
        return rows[0]["state"]
    states = {row["state"] for row in rows}
    if len(states) != 1 or any(row.get("coverage") == "partial" for row in rows):
        return "partial"
    return next(iter(states), "unavailable")


_Symptom = Literal["cache", "connection", "inventory", "driver"]


class _Warning(NamedTuple):
    entry: ReferenceType
    client: ReferenceType
    revision: str


class _MeshCheck:
    """Stage one pass. Publish warning continuity only after all readers finish."""

    def __init__(self, hass, previous):
        self.hass = hass
        self._previous = previous
        self.outages: dict[tuple[str, _Symptom], _Warning] = {}

    def warning(self, family, source, entry, client, *, symptom: _Symptom = "cache"):
        # A slot can acquire a different owner. Reloading an existing entry
        # can also replace its client without changing the displayed number.
        # A panel can miss the intervening check when the symptom changes.
        key = (source, symptom)
        prior = self._previous.get(key)
        if (
            prior
            and client is not None
            and prior.entry() is entry
            and prior.client() is client
        ):
            self.outages[key] = prior
            revision = prior.revision
        else:
            revision = token_hex(8)
            try:
                # Never keep a client alive or use its ID as the marker.
                self.outages[key] = _Warning(ref(entry), ref(client), revision)
            except TypeError:
                # Missing or non-referenceable owner. Start fresh next time.
                pass
        row = _row(family, "unavailable", source=source, outage_revision=revision)
        if symptom == "connection":
            row["server_connected"] = False
        elif symptom == "inventory":
            row["node_list_unavailable"] = True
        elif symptom == "driver":
            row["driver_not_ready"] = True
        return row

    def read(self, domain, family, provider):
        try:
            entries = self.hass.config_entries.async_entries(
                domain, include_ignore=False
            )
            if not entries:
                return (_row(family, "not_configured"),)
            # Bound the registry walk too. Disabled siblings consume no reader slots.
            if len(entries) > 2 * MAX_BRIDGES:
                return (_row(family, "partial", cache_limit="registry"),)
            entries = [e for e in entries if getattr(e, "disabled_by", None) is None]
            if not entries:
                return (_row(family, "disabled"),)
            if len(entries) > MAX_BRIDGES:
                return (_row(family, "partial", cache_limit="enabled_entries"),)
            loaded = []
            counts = {}
            for entry in entries:
                state = entry.state
                name = getattr(state, "value", state)
                if name == "loaded":
                    loaded.append(entry)
                    continue
                if type(name) is not str or name not in ENTRY_STATES:
                    name = "unknown"
                counts[name] = counts.get(name, 0) + 1
            pending = tuple((key, counts[key]) for key in ENTRY_STATES if key in counts)
            if not loaded:
                return (_row(family, "not_loaded", entry_states=pending),)
            rows = tuple(provider(self, loaded))
            if len(loaded) == len(entries):
                return rows
            # Counts describe the provider, even if Matter emits several transports.
            return tuple(
                {
                    **row,
                    "coverage": "partial",
                    "loaded": len(loaded),
                    "eligible": len(entries),
                    "entry_states": pending,
                }
                for row in rows
            )
        except _ACCESS_ERRORS:
            return (_row(family, "unavailable"),)


class MeshCache:
    """Keep the latest diagnostics and a short history of provider states only."""

    def __init__(self, hass):
        self._hass = hass
        self._checked = None
        self._epoch = None
        self._rows = ()
        self._history = deque(maxlen=HISTORY_LIMIT)
        self._packed = None
        self._outages = {}

    def refresh(self, *, at, steady):
        if self._checked is not None and 0 <= steady - self._checked < CHECK_INTERVAL:
            return
        epoch = observation_clock.suspend_epoch()
        if self._epoch != epoch:
            self._history.clear()
            self._packed = None
        if self._history:
            last, previous = self._history[-1]
            elapsed = steady - last
            if not 0 < elapsed < CHECK_TTL or abs(at - previous["at"] - elapsed) > 2:
                self._history.clear()
        readers = _MeshCheck(self._hass, self._outages if self._history else {})
        rows = []
        check = {"at": at}
        for domain, family, provider in _PROVIDERS:
            readings = readers.read(domain, family, provider)
            if observation_clock.suspend_epoch() != epoch:
                # Discard the entire pass, including providers read before
                # the interruption. The attempt still consumes its interval.
                self._checked = steady
                self._epoch = None
                self._rows = ()
                self._history.clear()
                self._outages.clear()
                self._packed = None
                return
            rows.extend({**row, "at": at} for row in readings)
            check[family] = _availability(readings)
        self._outages = readers.outages
        while self._history and steady - self._history[0][0] >= HISTORY_SECONDS:
            self._history.popleft()
        if self._history or any(
            check[key] != "not_configured" for _, key, _ in _PROVIDERS
        ):
            self._history.append((steady, check))
        self._packed = None
        self._rows = tuple(rows)
        self._checked = steady
        self._epoch = epoch

    def _pack_history(self, steady):
        """Share check times and send only changes per family, without identifiers."""
        if not self._history:
            return None
        while steady - self._history[0][0] >= HISTORY_SECONDS:
            self._history.popleft()
            self._packed = None
        if self._packed is None:
            packed = {"at": tuple(point["at"] for _, point in self._history)}
            for _, key, _ in _PROVIDERS:
                changes = []
                for index, (_, point) in enumerate(self._history):
                    if not changes or changes[-1][1] != point[key]:
                        changes.append((index, point[key]))
                if len(changes) > 1 or changes[0][1] != "not_configured":
                    packed[key] = tuple(changes)
            self._packed = packed
        return self._packed.copy() if len(self._packed) > 1 else None

    def snapshot(self, steady):
        """Project the current rows and history from one continuity decision."""
        if self._checked is None:
            return (_row("mesh", "waiting"),), None
        if self._epoch != observation_clock.suspend_epoch():
            # A paused clock cannot establish age. Drop even the prior
            # transport breakdown and aliases until the next complete pass.
            return tuple(_row(family, "stale") for _, family, _ in _PROVIDERS), None
        age = steady - self._checked
        if not 0 <= age < CHECK_TTL:
            return tuple(
                _row(r["family"], "stale", at=r["at"], check_age_s=max(0, age))
                for r in self._rows
            ), None
        rows = tuple({**row, "check_age_s": age} for row in self._rows)
        return rows, self._pack_history(steady)

    def rows(self, steady):
        return self.snapshot(steady)[0]

    def history(self, steady):
        return self.snapshot(steady)[1]
