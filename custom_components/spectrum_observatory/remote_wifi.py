"""Validation and freshness of optional Wi-Fi observation relays."""

from .observations import (
    _IFACE,
    MAX_INTERFACES,
    WIFI_BACKENDS,
    _wifi_reading,
    wifi_channel,
)
from .power import MAX_SOURCES, SOURCE_ID, _number

WIFI_TTL = 45
_NODE_STATES = {
    "fresh",
    "waiting",
    "unavailable",
    "no_interface",
    "no_iw",
    "unsupported",
}
_INTERFACE_STATES = {"fresh", "waiting", "unavailable"}


def _channels(raw):
    if not isinstance(raw, list) or len(raw) > 256:
        raise ValueError("Invalid channel list")
    seen = set()
    rows = []
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("Invalid channel")
        freq = row.get("frequency_mhz")
        count = row.get("count")
        if type(freq) is not int or not 100 <= freq <= 100_000 or freq in seen:
            raise ValueError("Invalid channel frequency")
        if type(count) is not int or not 1 <= count <= 10_000:
            raise ValueError("Invalid channel count")
        middle = _number(row.get("median_dbm"), -127, 0, "median_dbm")
        strongest = _number(row.get("strongest_dbm"), middle, 0, "strongest_dbm")
        band, channel = wifi_channel(freq)
        seen.add(freq)
        rows.append(
            {
                "frequency_mhz": freq,
                "band": band,
                "channel": channel,
                "count": count,
                "median_dbm": middle,
                "strongest_dbm": strongest,
            }
        )
    return sorted(rows, key=lambda row: row["frequency_mhz"])


def _survey(raw):
    if not isinstance(raw, list) or len(raw) > 1:
        raise ValueError("Invalid operating-channel survey")
    if not raw:
        return []
    row = raw[0]
    if not isinstance(row, dict) or type(row.get("frequency_mhz")) is not int:
        raise ValueError("Invalid operating-channel frequency")
    frequency = row["frequency_mhz"]
    if not 100 <= frequency <= 100_000:
        raise ValueError("Invalid operating-channel frequency")
    busy, noise = row.get("busy_pct"), row.get("noise_dbm")
    return [
        {
            "frequency_mhz": frequency,
            "noise_dbm": None
            if noise is None
            else _number(noise, -127, 0, "noise_dbm"),
            "busy_pct": None if busy is None else _number(busy, 0, 100, "busy_pct"),
        }
    ]


class RemoteWifiFeed:
    """Keep only the latest aggregate snapshot for each Wi-Fi collector."""

    def __init__(self):
        self._nodes = {}

    def accept(self, data, now):
        source = data.get("source")
        if not isinstance(source, str) or not SOURCE_ID.fullmatch(source):
            raise ValueError("Invalid source id")
        at = _number(data.get("measured_at"), now - WIFI_TTL, now + 5, "measured_at")
        old = self._nodes.get(source)
        if old and at <= old["measured_at"]:
            raise ValueError("Measurement is not newer than the last report")
        state = data.get("state")
        backend = data.get("backend")
        if backend is not None and backend not in WIFI_BACKENDS:
            raise ValueError("Unknown Wi-Fi observation backend")
        interfaces = data.get("interfaces")
        if (
            not isinstance(state, str)
            or state not in _NODE_STATES
            or not isinstance(interfaces, list)
        ):
            raise ValueError("Invalid Wi-Fi status")
        if len(interfaces) > MAX_INTERFACES:
            raise ValueError("Too many Wi-Fi interfaces")
        clean = []
        names = set()
        for item in interfaces:
            if not isinstance(item, dict):
                raise ValueError("Invalid Wi-Fi interface")
            name, status = item.get("name"), item.get("state")
            if not isinstance(name, str) or not _IFACE.fullmatch(name) or name in names:
                raise ValueError("Invalid Wi-Fi interface name")
            if not isinstance(status, str) or status not in _INTERFACE_STATES:
                raise ValueError("Invalid Wi-Fi interface status")
            channels = _channels(item.get("channels"))
            if bool(channels) != (status == "fresh"):
                raise ValueError("Wi-Fi status does not match the channel list")
            names.add(name)
            clean.append(
                {
                    "name": name,
                    "state": status,
                    "channels": channels,
                    "survey": _survey(item.get("survey", [])),
                }
            )
        flags = {item["state"] for item in clean}
        expected = next(
            (flag for flag in ("fresh", "waiting", "unavailable") if flag in flags),
            None,
        )
        if (
            expected is not None
            and expected != state
            or expected is None
            and state in {"fresh", "waiting"}
        ):
            raise ValueError("Wi-Fi source status is inconsistent")
        if old is None and len(self._nodes) >= MAX_SOURCES:
            oldest = min(self._nodes, key=lambda key: self._nodes[key]["measured_at"])
            if now - self._nodes[oldest]["measured_at"] <= WIFI_TTL:
                raise ValueError("Wi-Fi collector limit reached")
            del self._nodes[oldest]
        self._nodes[source] = {
            "id": source,
            "measured_at": at,
            **_wifi_reading(state, clean, backend=backend),
        }

    def summary(self, now):
        return [
            {**row, "state": "stale", "count": None, "interfaces": []}
            if now - row["measured_at"] > WIFI_TTL
            else row
            for _, row in sorted(self._nodes.items())
        ]
