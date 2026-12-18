"""Validation and freshness of optional Wi-Fi observation relays."""

from dataclasses import dataclass

from .measurements import MAX_SOURCES, SOURCE_ID, RetiredSources, remaining_lifetime
from .measurements import bounded_number as _number
from .observations import (
    _IFACE,
    MAX_INTERFACES,
    WIFI_BACKENDS,
    _wifi_reading,
    survey_interval,
    valid_duration,
    wifi_channel,
)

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


def _relative_signal(raw, total):
    """Validate a separate group of integer samples on the kernel 0..100 scale."""
    if not isinstance(raw, dict):
        raise ValueError("Invalid relative signal")
    count = raw.get("count")
    if type(count) is not int or not 1 <= count <= total:
        raise ValueError("Invalid relative sample count")
    middle = _number(raw.get("median"), 0, 100, "relative median")
    peak = raw.get("strongest")
    if type(peak) is not int or not middle <= peak <= 100:
        raise ValueError("Invalid relative peak")
    if (
        not (middle * (1 if count % 2 else 2)).is_integer()
        or (count == 1 and middle != peak)
        or (count == 2 and middle * 2 < peak)
    ):
        raise ValueError("Inconsistent relative median")
    return {"count": count, "median": middle, "strongest": peak}


def _frequency(row):
    """Accept whole MHz or a center exactly representable at kHz resolution."""
    frequency = _number(row.get("frequency_mhz"), 100, 100_000, "frequency_mhz")
    if frequency.is_integer():
        return int(frequency)
    if round(frequency * 1000) / 1000 != frequency:
        raise ValueError("Invalid sub-kHz frequency")
    return frequency


def _channels(raw):
    if not isinstance(raw, list) or len(raw) > 256:
        raise ValueError("Invalid channel list")
    seen = set()
    rows = []
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("Invalid channel")
        freq = _frequency(row)
        count = row.get("count")
        if freq in seen:
            raise ValueError("Invalid channel frequency")
        if type(count) is not int or not 1 <= count <= 10_000:
            raise ValueError("Invalid channel count")
        relative = (
            _relative_signal(row["relative_signal"], count)
            if "relative_signal" in row
            else None
        )
        if relative and relative["count"] == count:
            if (
                row.get("median_dbm") is not None
                or row.get("strongest_dbm") is not None
            ):
                raise ValueError("No dBm samples in a relative-only channel")
            middle = strongest = None
        else:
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
                **({"relative_signal": relative} if relative else {}),
            }
        )
    return sorted(rows, key=lambda row: row["frequency_mhz"])


def _survey(raw):
    if not isinstance(raw, list) or len(raw) > 1:
        raise ValueError("Invalid operating-channel survey")
    if not raw:
        return []
    row = raw[0]
    if not isinstance(row, dict):
        raise ValueError("Invalid operating-channel frequency")
    frequency = _frequency(row)
    busy, noise = row.get("busy_pct"), row.get("noise_dbm")
    rate = None if busy is None else _number(busy, 0, 100, "busy_pct")
    clean = {
        "frequency_mhz": frequency,
        "noise_dbm": None if noise is None else _number(noise, -127, 0, "noise_dbm"),
        "busy_pct": rate,
    }
    if "active_ms" in row or "busy_ms" in row:
        interval = survey_interval(row.get("active_ms"), row.get("busy_ms"))
        if interval is None or (rate is not None and rate != interval["busy_pct"]):
            raise ValueError("Invalid Wi-Fi survey interval")
        clean.update(interval)
    if "airtime_ms" in row:
        times = row["airtime_ms"]
        if (
            not isinstance(times, dict)
            or not times.keys() <= {"active", "rx", "tx"}
            or not times.keys() & {"rx", "tx"}
        ):
            raise ValueError("Invalid Wi-Fi airtime fields")
        active = times.get("active")
        if active != clean.get("active_ms", active) or any(
            not valid_duration(active, times[key])
            for key in ("rx", "tx")
            if key in times
        ):
            raise ValueError("Invalid Wi-Fi airtime interval")
        clean["airtime_ms"] = dict(times)
    return [clean]


@dataclass(frozen=True, slots=True)
class _Report:
    reading: dict
    deadline: float


class RemoteWifiFeed:
    """Keep only the latest aggregate snapshot for each Wi-Fi collector."""

    def __init__(self):
        self._retired = RetiredSources()
        self._nodes: dict[str, _Report] = {}

    def accept(self, data, now, *, steady_now=None):
        steady = now if steady_now is None else steady_now
        source = data.get("source")
        if not isinstance(source, str) or not SOURCE_ID.fullmatch(source):
            raise ValueError("Invalid source id")
        at = _number(data.get("measured_at"), now - WIFI_TTL, now + 5, "measured_at")
        remaining = remaining_lifetime(WIFI_TTL, now, at)
        if remaining <= 0:
            raise ValueError("Wi-Fi report has already expired")
        old = self._nodes.get(source)
        cutoff = (
            old.reading["measured_at"]
            if old is not None
            else self._retired.cutoff(source)
        )
        if at <= cutoff:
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
            oldest = min(
                (
                    key
                    for key, record in self._nodes.items()
                    if record.deadline <= steady
                    and now - record.reading["measured_at"] >= WIFI_TTL
                ),
                key=lambda key: self._nodes[key].deadline,
                default=None,
            )
            if oldest is None:
                raise ValueError("Wi-Fi collector limit reached")
            self._retired.replace(
                source, oldest, self._nodes.pop(oldest).reading["measured_at"]
            )
        self._nodes[source] = _Report(
            {
                "id": source,
                "measured_at": at,
                **_wifi_reading(state, clean, backend=backend),
            },
            steady + remaining,
        )

    def summary(self, steady):
        return [
            {**record.reading, "state": "stale", "count": None, "interfaces": []}
            if steady >= record.deadline
            else record.reading
            for _, record in sorted(self._nodes.items())
        ]
