"""Privacy-preserving summaries of existing OS and HA observation caches."""

import asyncio
import os
import re
import sys
from bisect import bisect_left
from collections import Counter, deque
from dataclasses import dataclass, field
from hashlib import blake2b
from heapq import heappush, heappushpop
from inspect import iscoroutine, iscoroutinefunction
from itertools import chain
from math import floor, inf, nextafter
from secrets import token_bytes
from statistics import median
from time import monotonic

from . import nl80211, observation_clock, wifi_worker

WIFI_STALE_S = 40
WIFI_AGE_MS = nl80211.WIFI_AGE_MS
BLE_SCAN_MODES = ("active", "passive", "auto")
BLE_AGE_S = 60
BLE_CHECK_STALE_S = 40
BLE_HISTORY_S = 20 * 60
BLE_HISTORY_ROWS = 120
BLE_INTERVAL_MAX_S = 20
_COMPLETE_BLE = ("fresh", "waiting")
MAX_BLE_RECORDS = 2048
MAX_BLE_SCANNERS = 16
MAX_BLE_ROSTER = 128
MAX_INTERFACES = nl80211.MAX_INTERFACES
WIFI_BACKENDS = ("iw", "nl80211")
_COMMON_SURVEY_ISSUES = frozenset({"timeout", "unavailable", "no_reading"})
SURVEY_ISSUES = {
    "nl80211": _COMMON_SURVEY_ISSUES | {"not_supported", "denied"},
    "iw": _COMMON_SURVEY_ISSUES | {"imprecise_frequency"},
}
MAX_IW_OUTPUT = 768 * 1024
_IFACE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,14}\Z")
_FREQ = re.compile(r"freq:\s+(\d{1,6})(?:\.(\d{1,3})|\s+MHz)?")
_SIGNAL = re.compile(r"signal:\s+(-?\d+(?:\.\d+)?)\s+dBm")
# iw 6.17 scan.c formats the signed quotient and signed remainder separately.
_SIGNED_MBM = re.compile(r"signal:\s+(0|-[1-9][0-9]{0,2})\.-(0[1-9]|[1-9][0-9])\s+dBm")
_RELATIVE = re.compile(r"signal:\s+(\d{1,3})/100")
_AGE = re.compile(r"last seen:\s+(\d{1,10})\s+ms ago")
_SURVEY_FREQ = re.compile(r"frequency:\s+(\d{1,6})\s+MHz(\s+\[in use\])?")
_SURVEY_NOISE = re.compile(r"noise:\s+(-?\d{1,3})\s+dBm")
_SURVEY_TIME = re.compile(
    r"(channel (?:active|busy|receive|transmit)|extension channel busy) time:\s+(\d{1,20})\s+ms"
)


def wifi_channel(frequency: int | float) -> tuple[str, int | None]:
    if not isinstance(frequency, int):
        return "Other", None
    if frequency == 2484:
        return "2.4 GHz", 14
    if frequency == 5935:
        return "6 GHz", 2
    for lo, hi, origin, step, band in (
        (2412, 2472, 2407, 5, "2.4 GHz"),
        (4910, 4980, 4000, 5, "4.9 GHz"),
        (5005, 5895, 5000, 5, "5 GHz"),
        (5955, 7115, 5950, 5, "6 GHz"),
        (58320, 69120, 56160, 2160, "60 GHz"),
    ):
        if lo <= frequency <= hi and (frequency - origin) % step == 0:
            return band, (frequency - origin) // step
    return "Other", None


def parse_wifi_cache(text: str, *, interface: str | None = None) -> list[dict]:
    """Read timestamped BSS entries. Never return SSIDs, BSSIDs or frame contents."""
    channels, _ = _iw_cache(text, interface, ())
    return channels


def _iw_cache(text, interface, centers):
    """Check up to 16 survey centers before filtering or grouping signals."""
    conflict = False

    def records():
        nonlocal conflict
        for freq, signal, age in _iw_records(text, interface):
            if centers and not conflict and age <= WIFI_AGE_MS:
                conflict = iw_offset_conflict(centers, freq)
            if signal is not None:
                yield freq, signal, age

    channels = _summarize_channels(records())
    return channels, conflict


def _iw_records(text, interface=None):
    """A timestamped center can be useful even without a usable signal."""
    freq = signal = age = None
    ambiguous = bad_signal = False
    in_bss = False
    for line in chain(text.splitlines(), ("BSS end",)):
        if line.startswith("BSS "):
            # iw prints an interface only when the kernel supplied an index.
            # Reject the entire mismatched dump, including any earlier rows.
            if interface is not None and "(on " in line:
                owner, end, suffix = line.partition("(on ")[2].partition(")")
                if not end or owner != interface or "(on " in suffix:
                    raise OSError("Wi-Fi cache interface changed")
            if not ambiguous and freq is not None and age is not None:
                yield freq, None if bad_signal else signal, age
            freq = signal = age = None
            ambiguous = bad_signal = False
            in_bss = True
        elif in_bss:
            line = line.strip()
            if line.startswith("freq:"):
                # iw 6.17 scan.c prints "%d.%d" with an unpadded kHz offset.
                match = _FREQ.fullmatch(line)
                if freq is not None or not match:
                    ambiguous = True
                else:
                    freq = nl80211.center_mhz(int(match[1]), int(match[2] or 0))
                    ambiguous |= freq is None
            elif line.startswith("signal:"):
                bad_signal |= signal is not None
                if match := _SIGNAL.fullmatch(line):
                    signal = float(match[1])
                elif match := _SIGNED_MBM.fullmatch(line):
                    signal = (int(match[1]) * 100 - int(match[2])) / 100
                elif match := _RELATIVE.fullmatch(line):
                    signal = nl80211.RelativeSignal(int(match[1]))
                else:
                    bad_signal = True
            elif match := _AGE.fullmatch(line):
                ambiguous |= age is not None
                age = int(match[1])


def _summarize_channels(records):
    groups: dict[int | float, tuple[list[float], list[int]]] = {}
    for freq, signal, age in records:
        if not (
            100 <= freq <= 100_000
            and 0 <= age <= WIFI_AGE_MS
            and (freq in groups or len(groups) < 256)
        ):
            continue
        if isinstance(signal, nl80211.RelativeSignal):
            if 0 <= signal.value <= 100:
                groups.setdefault(freq, ([], []))[1].append(signal.value)
        elif -127 <= signal <= 0:
            groups.setdefault(freq, ([], []))[0].append(signal)
    rows = []
    for freq, (values, relative) in sorted(groups.items()):
        band, channel = wifi_channel(freq)
        row = {
            "band": band,
            "frequency_mhz": freq,
            "channel": channel,
            "count": len(values) + len(relative),
            "median_dbm": round(median(values), 2) if values else None,
            "strongest_dbm": max(values, default=None),
        }
        if relative:
            row["relative_signal"] = {
                "count": len(relative),
                "median": median(relative),
                "strongest": max(relative),
            }
        rows.append(row)
    return rows


def _wifi_reading(state, interfaces=(), *, backend=None, total=None):
    visible = [row for interface in interfaces for row in interface["channels"]]
    return {
        "state": state,
        "backend": backend,
        "interfaces": list(interfaces),
        **(
            {"interface_total": total}
            if total is not None and total > len(interfaces)
            else {}
        ),
        "count": sum(row["count"] for row in visible) if visible else None,
    }


def stale_wifi_reading(reading):
    stale = {**reading, "state": "stale", "interfaces": [], "count": None}
    stale.pop("interface_total", None)
    return stale


def iw_offset_conflict(centers, frequency):
    """iw truncates survey centers that may be more precise in the BSS cache."""
    whole = floor(frequency)
    return frequency != whole and whole in centers


def _survey(text, previous, *, identity_known=True, interface=None):
    """Use in-use records only. Multiple channels cannot share a counter baseline."""
    centers = []
    selected = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Survey data from"):
            if interface is not None and line != f"Survey data from {interface}":
                raise OSError("Wi-Fi survey interface changed")
            # A new record may have no frequency at all.
            selected = False
        elif match := _SURVEY_FREQ.fullmatch(line):
            selected = bool(match[2])
            if selected:
                if len(centers) == nl80211.MAX_SURVEY_CHANNELS:
                    return [], None, ()
                fields = {}
                centers.append((int(match[1]), fields))
        elif line.startswith("frequency:"):
            return [], None, ()
        elif selected:
            if line.startswith("noise:"):
                if "noise" in fields:
                    return [], None, ()
                match = _SURVEY_NOISE.fullmatch(line)
                fields["noise"] = int(match[1]) if match else None
            elif match := _SURVEY_TIME.fullmatch(line):
                if match[1] in fields:
                    return [], None, ()
                fields[match[1]] = int(match[2])
    readings = [
        nl80211.SurveyCounters(
            frequency,
            fields.get("noise"),
            fields.get("channel active"),
            fields.get("channel busy"),
            receive=fields.get("channel receive"),
            transmit=fields.get("channel transmit"),
            ext_busy=fields.get("extension channel busy"),
        )
        for frequency, fields in centers
    ]
    if len(readings) != 1:
        return [], None, nl80211.survey_group(readings)
    rows, point = _survey_reading(readings[0], previous, identity_known=identity_known)
    return rows, point, ()


def valid_duration(active, value):
    """Require a bounded interval delta within the reported active time."""
    return (
        type(active) is int
        and type(value) is int
        and 1 <= active < 2**32
        and 0 <= value <= active
    )


def survey_interval(active, busy):
    """Expose comparable millisecond deltas only, never cumulative totals."""
    if not valid_duration(active, busy):
        return None
    return {"active_ms": active, "busy_ms": busy, "busy_pct": 100 * busy / active}


@dataclass(frozen=True, slots=True)
class _SurveyPoint:
    frequency: float
    checked: float
    active: int
    counters: dict[str, int]


CHANNEL_INTERVALS = {
    "airtime_ms": {"rx", "tx"},
    "channel_times_ms": {"bss_rx", "ext_busy"},
    "channel_scan_ms": {"scan"},
}


BUSY_ISSUES = frozenset(
    {
        "unknown_identity",
        "baseline",
        "channel_changed",
        "gap",
        "counters_decreased",
        "no_active_time",
        "invalid_interval",
    }
)


def _comparison_issue(point, previous, identity_known):
    if not identity_known:
        return "unknown_identity"
    if previous is None:
        return "baseline"
    if previous.frequency != point.frequency:
        return "channel_changed"
    if not 0 < point.checked - previous.checked < WIFI_STALE_S:
        return "gap"
    return None


def _survey_reading(reading: nl80211.SurveyCounters, previous, *, identity_known=True):
    frequency, noise, active_time = reading.frequency, reading.noise, reading.active
    if not 100 <= frequency <= 100_000:
        return [], None
    if noise is not None and not -127 <= noise <= 0:
        noise = None
    checked = monotonic()
    counters = reading.valid_counters()
    point = (
        _SurveyPoint(frequency, checked, active_time, counters) if counters else None
    )
    if point is None and noise is None:
        return [], None
    row = {"frequency_mhz": frequency, "noise_dbm": noise, "busy_pct": None}
    if point is None:
        return [row], None
    issue = _comparison_issue(point, previous, identity_known)
    if "busy" in counters and (issue or "busy" not in previous.counters):
        row["busy_issue"] = issue or "baseline"
    if issue is None:
        active = point.active - previous.active
        # A missing or reset direction cannot supply a delta. Other counters
        # on the same channel may still be comparable.
        airtime = {}
        channel_times = {}
        for key, value in counters.items():
            if key not in previous.counters:
                continue
            delta = value - previous.counters[key]
            if key == "busy":
                if interval := survey_interval(active, delta):
                    row.update(interval)
                elif active < 0 or delta < 0:
                    row["busy_issue"] = "counters_decreased"
                elif active == delta == 0:
                    row["busy_issue"] = "no_active_time"
                else:
                    row["busy_issue"] = "invalid_interval"
            elif valid_duration(active, delta):
                if key == "scan":
                    # Older relays validate the exact keys in channel_times_ms.
                    row["channel_scan_ms"] = {"active": active, "scan": delta}
                elif key in ("rx", "tx"):
                    airtime[key] = delta
                else:
                    channel_times[key] = delta
        if channel_times:
            row["channel_times_ms"] = {"active": active, **channel_times}
        if airtime:
            row["airtime_ms"] = {"active": active, **airtime}
    return [row], point


def _group_readings(channels, old, previous, identity):
    """Compare one interface's complete set, with a separate baseline per frequency."""
    if not channels:
        return {}
    result = {}
    if any(row.noise is not None for row in channels):
        result["noise_by_channel"] = [
            {"frequency_mhz": row.frequency, "noise_dbm": row.noise} for row in channels
        ]
    # Use the same comparison and counter validation as a single channel.
    # Group membership changes reset every timer, even on a shared frequency.
    key = ("multi", identity, tuple(row.frequency for row in channels))
    baselines = old.get(key, {})
    points = {}
    intervals = []
    airtime = []
    for channel in channels:
        frequency = channel.frequency
        rows, point = _survey_reading(
            channel, baselines.get(frequency), identity_known=identity is not None
        )
        if point is not None and identity is not None:
            points[frequency] = point
        reading = rows[0] if rows else {}
        interval = {"frequency_mhz": frequency}
        if "busy_ms" in reading:
            interval.update(active_ms=reading["active_ms"], busy_ms=reading["busy_ms"])
        else:
            interval["busy_issue"] = reading.get("busy_issue", "no_reading")
        intervals.append(interval)

        times = {"frequency_mhz": frequency}
        for name in CHANNEL_INTERVALS:
            if name in reading:
                times[name] = reading[name]
        airtime.append(times)
    if points:
        previous[key] = points
    if any(row.get("busy_issue") != "no_reading" for row in intervals):
        result["busy_by_channel"] = intervals
    if any(len(row) > 1 for row in airtime):
        result["airtime_by_channel"] = airtime
    return result


def tx_rows(levels):
    return [
        {"mbm": value} if link is None else {"link": link, "mbm": value}
        for link, value in levels
    ]


def _interface_result(
    name,
    state,
    channels,
    survey,
    issue,
    settings=(),
    *,
    local_phy=None,
    group=None,
):
    result = {"name": name, "state": state, "channels": channels, "survey": survey}
    if local_phy is not None:
        result["local_phy"] = local_phy
    # A driver can enumerate a link even when both optional reads fail.
    if settings and settings[0].link is not None:
        result["reported_links"] = [s.link for s in settings]
    levels = [(s.link, s.mbm) for s in settings if s.mbm is not None]
    if levels:
        result["tx_levels"] = tx_rows(levels)
    centers = []
    punctures = []
    s1g = []
    operating = []
    for setting in settings:
        if setting.frequency is None:
            continue
        row = {"frequency_mhz": setting.frequency}
        if setting.link is not None:
            row["link"] = setting.link
        if setting.width is not None:
            row["width_mhz"] = setting.width
        operating.append(row)
        if setting.s1g:
            narrow = {"center_khz": setting.s1g.center_khz}
            if setting.s1g.primary_2mhz:
                narrow["primary_2mhz"] = True
            if setting.link is not None:
                narrow["link"] = setting.link
            s1g.append(narrow)
        elif setting.puncturing:
            center, bitmap = setting.puncturing
            layout = {"center_mhz": center, "bitmap": bitmap}
            if setting.link is not None:
                layout["link"] = setting.link
            punctures.append(layout)
        elif setting.centers:
            block = {"centers_mhz": list(setting.centers)}
            if setting.link is not None:
                block["link"] = setting.link
            centers.append(block)
    if s1g:
        result["s1g_channels"] = s1g
    if centers:
        result["channel_centers"] = centers
    if punctures:
        result["puncturing"] = punctures
    if operating:
        result["operating_channels"] = operating
    if group:
        result.update(group)
    elif not survey:
        result["survey_issue"] = issue or "no_reading"
    return result


def channel_revisions(reading, previous, revision, *, ids=None, previous_ids=None):
    """Track interface and channel continuity without publishing driver IDs."""
    if not reading.get("interfaces"):
        return reading
    previous_ids = previous_ids or {}
    prior = {}
    if previous and previous.get("backend") == reading.get("backend"):
        prior = {row["name"]: row for row in previous["interfaces"]}
    interfaces = []
    for row in reading["interfaces"]:
        name = row["name"]
        last = prior.get(name, {})
        if ids is not None and (
            ids.get(name) != previous_ids.get(name)
            or row.get("local_phy") != last.get("local_phy")
        ):
            last = {}
        # An empty cache ends channel continuity, but the same interface can
        # still report transmit power or survey data and keep its shortcut.
        if ids is not None and "local_phy" in row:
            row = {
                **row,
                "interface_revision": last.get("interface_revision", revision),
            }
        if row["channels"]:
            row = {**row, "channel_revision": last.get("channel_revision", revision)}
        interfaces.append(row)
    return {**reading, "interfaces": interfaces}


def cache_omissions(reading):
    """Count known omissions from a contributing cache, never managed links."""
    total = reading.get("interface_total")
    if total is None or len(reading["interfaces"]) != MAX_INTERFACES:
        return 0
    return total - MAX_INTERFACES


def cache_contributors(reading, local_ids=None):
    """Compare only interfaces contributing results, independent of listing order."""
    if not reading or reading.get("count") is None:
        return None
    return reading.get("backend"), frozenset(
        (
            row["name"],
            row.get("local_phy"),
            local_ids.get(row["name"]) if local_ids else None,
        )
        for row in reading["interfaces"]
        if row["channels"]
    )


def _interface_reading(interfaces, backend, total):
    states = {item["state"] for item in interfaces}
    state = next(
        (s for s in ("fresh", "waiting", "unavailable") if s in states), "no_interface"
    )
    return _wifi_reading(state, interfaces, backend=backend, total=total)


def valid_radio_times(times):
    """Check a complete interval without assuming the driver supplies active time."""
    return (
        isinstance(times, dict)
        and len(times) >= 2
        and times.keys() <= {"elapsed", "active", "rx", "tx", "scan"}
        and type(elapsed := times.get("elapsed")) is int
        and 0 < elapsed < WIFI_STALE_S * 1000
        and all(valid_duration(elapsed, value) for value in times.values())
    )


_QUEUE_GAUGES = frozenset(nl80211.TXQ_BACKLOG.values())
_QUEUE_COUNTERS = frozenset(nl80211.TXQ_COUNTERS.values())


def valid_tx_queue(report):
    """Require a bounded duration exactly when interval counters are present."""
    if not isinstance(report, dict) or not report:
        return False
    if not report.keys() <= _QUEUE_GAUGES | _QUEUE_COUNTERS | {"elapsed_ms"}:
        return False
    if not all(type(v) is int and 0 <= v <= 0xFFFFFFFF for v in report.values()):
        return False
    if report.keys() & _QUEUE_COUNTERS:
        return 0 < report.get("elapsed_ms", 0) < WIFI_STALE_S * 1000
    return "elapsed_ms" not in report


def _queue_reading(stats, identity, old, previous):
    """Keep gauges independent of counter continuity and reader identity."""
    if not stats:
        return None
    report = {key: stats[key] for key in _QUEUE_GAUGES if key in stats}
    counters = {key: stats[key] for key in _QUEUE_COUNTERS if key in stats}
    if not counters or identity is None:
        return report
    checked = monotonic()
    previous[identity] = checked, counters
    if identity not in old:
        return report
    start, baseline = old[identity]
    elapsed = round((checked - start) * 1000)
    shared = counters.keys() & baseline.keys()
    # Any decrease could be a reset of the queue. Never guess a wrap count.
    if (
        shared
        and 0 < elapsed < WIFI_STALE_S * 1000
        and all(counters[key] >= baseline[key] for key in shared)
    ):
        report["elapsed_ms"] = elapsed
        report.update({key: counters[key] - baseline[key] for key in shared})
    return report


def _radio_interval(snap, old, previous):
    if snap.wdev is None or not snap.radio_counters:
        return None
    key = ("radio", snap.index, snap.wdev, snap.phy)
    checked = monotonic()
    previous[key] = (checked, snap.radio_counters)
    if key not in old:
        return None
    start, baseline = old[key]
    elapsed = round((checked - start) * 1000)
    if not 0 < elapsed < WIFI_STALE_S * 1000:
        return None
    # An explicit total reset invalidates the interval. Independently
    # optional counters can disappear or reset without affecting siblings.
    if (
        "active" in baseline
        and "active" in snap.radio_counters
        and snap.radio_counters["active"] < baseline["active"]
    ):
        return None
    times = {"elapsed": elapsed}
    for name, value in snap.radio_counters.items():
        if name in baseline and valid_duration(
            elapsed, delta := value - baseline[name]
        ):
            times[name] = delta
    return times if valid_radio_times(times) else None


@dataclass(slots=True)
class _CacheWindow:
    """Stage a selection until the enclosing check passes its deadline."""

    offset: int
    include_phy: bool = False
    following: int | None = None
    members: frozenset[nl80211.InterfaceIdentity] = field(
        default_factory=frozenset, repr=False
    )
    identities: dict[str, tuple[int | None, int | None, int | None]] = field(
        default_factory=dict
    )

    def remember(self, name, channels, index, wdev, phy):
        # A PHY alone can break a trend, never authorize a counter delta.
        if (channels or self.include_phy) and (wdev is not None or phy is not None):
            self.identities[name] = (index, wdev, phy)


async def _read_native_cache(previous, *, deadline=None, window=None):
    old = dict(previous)
    previous.clear()
    try:
        snapshots = await wifi_worker.async_read(
            nl80211.read_snapshot,
            deadline=deadline,
            offset=window.offset if window else 0,
        )
    except OSError:
        return _wifi_reading("unavailable", backend="nl80211")
    interfaces = []
    if window is not None:
        window.following = snapshots.next_offset
        window.members = snapshots.members
    for snap in snapshots.interfaces:
        name = f"radio-{snap.index}"
        channels = _summarize_channels(snap.records or ())
        state = (
            "unavailable"
            if snap.records is None
            else "fresh"
            if channels
            else "waiting"
        )
        key = (snap.index, snap.wdev, snap.phy)
        if window is not None:
            window.remember(name, channels, snap.index, snap.wdev, snap.phy)
        survey, counts = (
            _survey_reading(
                snap.survey, old.get(key), identity_known=snap.wdev is not None
            )
            if snap.survey
            else ([], None)
        )
        if counts is not None and snap.wdev is not None:
            previous[key] = counts
        interface = _interface_result(
            name,
            state,
            channels,
            survey,
            snap.survey_issue,
            snap.settings,
            group=_group_readings(
                snap.channel_group,
                old,
                previous,
                key if snap.wdev is not None else None,
            ),
            local_phy=snap.phy if window and window.include_phy else None,
        )
        if "local_phy" in interface and snap.radio_mask is not None:
            interface["local_radio_mask"] = snap.radio_mask
        queue_key = ("queue", *key) if snap.wdev is not None else None
        if queue := _queue_reading(snap.tx_queue, queue_key, old, previous):
            interface["tx_queue"] = queue
        if times := _radio_interval(snap, old, previous):
            interface["radio_times_ms"] = times
        interfaces.append(interface)
    return _interface_reading(interfaces, "nl80211", snapshots.total)


def _iw_setting(link, fields):
    power = frequency = width = None
    level = fields.get("txpower") or ""
    if match := re.fullmatch(r"txpower (-?[0-9]{1,3})\.(-?)([0-9]{2}) dBm", level):
        whole, sign, fraction = match.groups()
        magnitude = abs(int(whole)) * 100 + int(fraction)
        value = -magnitude if sign or whole.startswith("-") else magnitude
        if not (sign and int(whole) > 0) and nl80211.valid_tx_level(value):
            power = value
    channel = fields.get("channel") or ""
    match = re.match(r"channel -?[0-9]+ \(([0-9]{1,6}) MHz\)(?=,| |$)", channel)
    if match:
        frequency = nl80211.center_mhz(int(match[1]), 0)
        if frequency and (
            label := re.match(
                r", width: (80\+80|[0-9]{1,3}) MHz(?=,| |$)", channel[match.end() :]
            )
        ):
            candidate = label[1] if label[1] == "80+80" else int(label[1])
            if candidate in nl80211.CHANNEL_WIDTHS:
                width = candidate
    layout = None
    centers = ()
    if width and (
        suffix := re.fullmatch(
            r", center1: ([0-9]{1,6}) MHz(?:, center2: ([0-9]{1,6}) MHz)?"
            r"(?:, punctured: ([^,]*))?",
            channel[match.end() + label.end() :],
        )
    ):
        values = tuple(int(value) for value in suffix.groups()[:2] if value)
        centers = nl80211.channel_centers(frequency, width, values)
        if len(centers) == 1 and re.fullmatch(r"0x[0-9a-f]{1,4}", suffix[3] or ""):
            layout = nl80211.channel_puncturing(
                frequency, width, centers[0], int(suffix[3], 16)
            )
    return nl80211.LinkSetting(link, power, frequency, width, layout, centers)


def _iw_settings(lines):
    """Keep control-channel settings separate from center1, center2 and surveys."""
    records = {None: {}}
    link = None
    for line in lines:
        if line.startswith("MLD with links"):
            if records != {None: {}}:
                return ()
            records.clear()
        elif line.startswith("- link"):
            match = re.match(r"- link ID\s+([0-9]{1,2})(?:\s|$)", line)
            if None in records or not match:
                return ()
            link = int(match[1])
            if link >= nl80211.MAX_MLO_LINKS or link in records:
                return ()
            records[link] = {}
        elif link in records:
            key = line.split(" ", 1)[0]
            fields = records[link]
            fields[key] = line if key not in fields else None
        else:
            return ()
    settings = (_iw_setting(i, records[i]) for i in sorted(records))
    return tuple(
        s
        for s in settings
        if s.link is not None or s.mbm is not None or s.frequency is not None
    )


_IW_QUEUE_HEADER = (
    "qsz-byt\tqsz-pkt\tflows\tdrops\tmarks\toverlmt\thashcol\ttx-bytes\ttx-packets"
)
_IW_QUEUE_FIELDS = (
    "backlog_bytes",
    "backlog_packets",
    "flows",
    "drops",
    "ecn_marks",
    "overlimit",
    "collisions",
    "dequeued_bytes",
    None,
    "dequeued_packets",
)


def _iw_queue(lines, position):
    """Read only the interface table from iw dev, never a peer or TID."""
    if position + 2 >= len(lines):
        return None
    title, header, values = lines[position : position + 3]
    if title not in ("\t\tmulticast TXQ:", "\tmulticast TXQ:"):
        return None
    indent = title.removesuffix("multicast TXQ:") + "\t"
    # iw 5.4 through 6.17 use a 150-byte buffer for both lines including
    # two newlines and a terminator. At capacity the final digit is uncertain.
    if (
        header != indent + _IW_QUEUE_HEADER
        or not values.startswith(indent)
        or len(header) + len(values) + 2 >= 149
    ):
        return None
    # Missing fields are blank. A second tab before tx-packets is padding.
    fields = values[len(indent) :].split("\t")
    if len(fields) != len(_IW_QUEUE_FIELDS):
        return None
    stats = {}
    for key, raw in zip(_IW_QUEUE_FIELDS, fields, strict=True):
        if not raw:
            continue
        if (
            key is None
            or not re.fullmatch(r"[0-9]{1,10}", raw)
            or int(raw) > 0xFFFFFFFF
        ):
            return None
        stats[key] = int(raw)
    return stats or None


def _iw_devices(
    text: str,
    offset: int,
    include_phy: bool,
) -> tuple[
    list[
        tuple[
            str,
            tuple[str, int, int] | None,
            bool,
            tuple[nl80211.LinkSetting, ...],
            int | None,
            dict[str, int] | None,
        ]
    ],
    int,
    int,
    frozenset[nl80211.InterfaceIdentity],
]:
    """Check all identity claims, including unnamed and unqueryable devices."""
    devices = {}
    owners = {}
    settings = {}
    queue_positions = {}
    phys = {}
    phy = None
    invalid_heading = False
    invalid_phys = set()
    ambiguous = set()
    name = None
    in_record = False
    lines = text.splitlines()
    for position, raw in enumerate(lines):
        line = raw.strip()
        if line.startswith("phy#"):
            match = re.fullmatch(r"phy#([0-9]{1,10})", line)
            phy = int(match[1]) if match else None
            if phy is not None and phy > 0xFFFFFFFF:
                phy = None
            # A malformed heading applies to the whole group. Listings
            # with no heading can still identify interfaces by ifindex and WDEV.
            invalid_heading = phy is None
            in_record = False
        elif line.startswith(("Interface ", "Unnamed/non-netdev interface")):
            in_record = True
            name = None
            if line.startswith("Interface "):
                candidate = line.removeprefix("Interface ").strip()
                if _IFACE.fullmatch(candidate):
                    name = candidate
                    if invalid_heading:
                        invalid_phys.add(name)
                    if name in devices:
                        ambiguous.add(name)
                    else:
                        devices[name] = {}
                        phys[name] = phy
        elif (
            include_phy
            and in_record
            and name is not None
            and line.startswith("multicast TXQ")
        ):
            # Only the local Core view accepts iw queues. Parse selected
            # interfaces after checking duplicate headings and ownership.
            queue_positions[name] = position if name not in queue_positions else None
        elif (
            in_record
            and name is not None
            and line.startswith(("txpower", "channel ", "MLD with links", "- link"))
        ):
            settings.setdefault(name, []).append(line)
        elif in_record and (match := re.fullmatch(r"(ifindex|wdev)(?:\s+(.*))?", line)):
            key, raw_value = match.groups()
            value = _iw_identifier(key, raw_value or "")
            if value is None:
                if name is not None:
                    ambiguous.add(name)
                continue
            claim = (key, value)
            if claim in owners:
                ambiguous.update((name, owners[claim]))
            else:
                owners[claim] = name
            if name is not None:
                if key in devices[name]:
                    ambiguous.add(name)
                devices[name][key] = value

    # Resolve all claims before rotating the query window. A device outside
    # this window can still disappear or invalidate a selected identity.
    members = (
        frozenset(
            (ids["ifindex"], ids["wdev"], phys[name])
            for name, ids in devices.items()
            if name not in ambiguous and len(ids) == 2 and phys[name] is not None
        )
        if include_phy
        else frozenset()
    )
    selected = []
    names, following = nl80211.interface_window(phys, ambiguous, offset)
    for name in names:
        ids = devices[name]
        position = queue_positions.get(name)
        identity = (
            (name, ids["ifindex"], ids["wdev"])
            if len(ids) == 2 and name not in invalid_phys
            else None
        )
        selected.append(
            (
                name,
                identity,
                name in ambiguous,
                _iw_settings(settings.get(name, ())),
                phys[name],
                _iw_queue(lines, position) if position is not None else None,
            )
        )
    return selected, len(devices), following, members


def _iw_identifier(key: str, value: str) -> int | None:
    if key == "ifindex":
        if re.fullmatch(r"[1-9][0-9]{0,9}", value):
            index = int(value)
            if index <= 0x7FFFFFFF:
                return index
    elif re.fullmatch(r"0x[0-9a-fA-F]{1,16}", value):
        return int(value, 16)
    return None


async def read_wifi_cache(
    run,
    previous=None,
    *,
    deadline=None,
    rotation=None,
    local_ids=None,
    local_members=None,
    include_phy=False,
):
    """Only Core requests the local inventory number. Contributor IDs stay private."""
    if local_ids is not None:
        local_ids.clear()
    if local_members is not None:
        local_members.clear()
    if deadline is None:
        deadline = monotonic() + WIFI_STALE_S
    epoch = observation_clock.suspend_epoch()
    staged = {} if previous is None else dict(previous)
    if previous is not None:
        previous.clear()

    # A cancelled or late check breaks the pair, even before the first read.
    repeat = rotation.repeat if rotation else False
    if rotation:
        rotation.interrupt()

    def expired():
        return monotonic() >= deadline or epoch != observation_clock.suspend_epoch()

    async def guarded_iw(*args):
        if expired():
            raise TimeoutError
        return await run(*args)

    if run is run_iw and sys.platform != "linux":
        return _wifi_reading("unsupported")
    if expired():
        return _wifi_reading("unavailable")
    window = _CacheWindow(rotation.offset if rotation else 0, include_phy=include_phy)
    # Choose once. Failure never retries through a second transport.
    if run is run_iw and nl80211.native_available():
        reading = await _read_native_cache(staged, deadline=deadline, window=window)
    else:
        reading = await _read_iw_cache(guarded_iw, staged, window, expired)
    if expired():
        return _wifi_reading("unavailable", backend=reading.get("backend"))
    if rotation and window.following is not None:
        rotation.repeat = repeat
        rotation.advance(
            reading.get("interface_total", len(reading["interfaces"])),
            window.following,
        )
    if previous is not None:
        previous.update(staged)
    if local_ids is not None:
        local_ids.update(window.identities)
    if local_members is not None and include_phy:
        local_members.update(window.members)
    return reading


def _iw_readings(name, dump, survey_text, issue, previous, identity_known):
    """Parse both bounded replies off the event loop, with independent failures."""
    survey, point, group = [], None, ()
    if survey_text is not None:
        try:
            survey, point, group = _survey(
                survey_text, previous, identity_known=identity_known, interface=name
            )
        except OSError:
            issue = "unavailable"
    # iw 6.17 survey.c omits offsets. Keep only the in-use frequencies,
    # never a second inventory of all frequencies in the cache.
    centers = {row.frequency for row in group}
    if survey:
        centers.add(survey[0]["frequency_mhz"])
    if dump is None:
        return None, survey, point, group, issue
    try:
        channels, conflict = _iw_cache(dump, name, centers)
    except OSError:
        # A mismatched cache cannot establish a survey conflict.
        return None, survey, point, group, issue
    if conflict:
        return channels, [], None, (), "imprecise_frequency"
    return channels, survey, point, group, issue


async def _read_iw_cache(run, previous, window, expired):
    """Parse the bounded iw fallback when native reads are unavailable."""
    try:
        text = await run("dev")
        if expired():
            raise TimeoutError
    except FileNotFoundError:
        previous.clear()
        return _wifi_reading("no_iw")
    except (OSError, TimeoutError):
        previous.clear()
        return _wifi_reading("unavailable", backend="iw")
    devices, total, window.following, window.members = await asyncio.to_thread(
        _iw_devices, text, window.offset, window.include_phy
    )
    if not devices:
        previous.clear()
        return _wifi_reading("no_interface", backend="iw")
    old = dict(previous)
    previous.clear()

    async def read_interface(name, identity, ambiguous, settings, phy, stats):
        if ambiguous:
            return _interface_result(name, "unavailable", [], [], "unavailable")
        # The table belongs to the listing, before any per-interface delays.
        queue_key = ("iw_queue", identity, phy) if identity is not None else None
        queue = _queue_reading(stats, queue_key, old, previous)
        try:
            dump = await run("dev", name, "scan", "dump")
        except OSError:
            dump = None
        issue = None
        try:
            survey_text = await run("dev", name, "survey", "dump")
        except OSError as err:
            survey_text = None
            issue = "timeout" if isinstance(err, TimeoutError) else "unavailable"
        if expired():
            return _interface_result(name, "unavailable", [], [], "timeout")
        key = (identity, phy)
        channels, survey, point, group, issue = await asyncio.to_thread(
            _iw_readings,
            name,
            dump,
            survey_text,
            issue,
            old.get(key),
            identity is not None,
        )
        if channels is None:
            channels, state = [], "unavailable"
        else:
            state = "fresh" if channels else "waiting"
        index, wdev = identity[1:] if identity is not None else (None, None)
        window.remember(name, channels, index, wdev, phy)
        if point is not None and identity is not None:
            previous[key] = point
        result = _interface_result(
            name,
            state,
            channels,
            survey,
            issue,
            settings,
            group=_group_readings(
                group, old, previous, key if identity is not None else None
            ),
            local_phy=phy if window.include_phy else None,
        )
        if queue:
            result["tx_queue"] = queue
        return result

    interfaces = await asyncio.gather(*(read_interface(*device) for device in devices))
    return _interface_reading(interfaces, "iw", total)


async def run_iw(*args):
    """Run a small, time- and size-bounded read-only iw command without a shell."""
    if args != ("dev",) and not (
        len(args) == 4
        and args[0] == "dev"
        and _IFACE.fullmatch(args[1])
        and args[2:] in (("scan", "dump"), ("survey", "dump"))
    ):
        raise ValueError("Not an allowed cache command")
    proc = await asyncio.create_subprocess_exec(
        "iw",
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={**os.environ, "LC_ALL": "C"},
    )
    try:
        buf = bytearray()
        async with asyncio.timeout(2):
            while chunk := await proc.stdout.read(16 * 1024):
                buf.extend(chunk)
                if len(buf) > MAX_IW_OUTPUT:
                    raise OSError("Oversized iw output")
            if await proc.wait() != 0:
                raise OSError("Could not read the Wi-Fi cache")
        return buf.decode("utf-8", errors="replace")
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            # Drain the pipe before waiting, including on limit or cancellation.
            await proc.communicate()


def _signal_stats(values):
    return {
        "median_dbm": round(median(values), 2) if values else None,
        "strongest_dbm": max(values) if values else None,
    }


def _ble_reading(state, scanners, count=None, values=None):
    return {
        "state": state,
        "count": count,
        "scanners": scanners,
        **({"signal_count": len(values)} if values is not None else {}),
        **_signal_stats(values),
    }


@dataclass(frozen=True, slots=True)
class _ScannerStatus:
    mode: str | None
    requested_mode: str | None
    scanner_type: str | None
    connectable: bool | None
    scan_state: str | None
    slots: tuple[int, int] | None
    attempts: int | None


@dataclass(frozen=True, slots=True)
class _ScannerAlias:
    """Keep the last known transport even when a check omits optional details."""

    slot: int
    after: float | None
    scanner_type: str | None = None


@dataclass(frozen=True, slots=True)
class _Scanner:
    slot: int
    after: float | None
    status: _ScannerStatus | None


def valid_cached_tx(value):
    """Exclude ambiguous transport sentinels. Zero dBm is valid TX metadata."""
    return type(value) is int and -127 < value < 127


class _BluetoothReadError(Exception):
    """A provider interrupted a required read. Never include private data."""


def _provider_records(records):
    """Translate only iterator errors. Keep the existing lazy read limits."""
    try:
        # Do not forward close() to a provider-owned stream at the limit.
        for record in records:
            yield record
    except Exception:
        raise _BluetoothReadError from None


def _optional_ble_field(record, name, default=None):
    """A third-party property may raise its own exception during removal."""
    try:
        return getattr(record, name, default)
    except Exception:
        return None


def _cached_tx(info):
    value = _optional_ble_field(info, "tx_power")
    return value if valid_cached_tx(value) else None


@dataclass(slots=True)
class _ReportCounts:
    """Anonymous rolling counts for one scanner or all unmatched reports."""

    count: int = 0
    signal_count: int = 0
    expiring_signals: list[float] = field(default_factory=list)
    expiring_unmeasured: list[float] = field(default_factory=list)

    def add(self, value, expiry):
        self.count += 1
        if value is not None:
            self.signal_count += 1
        if expiry is not None:
            # One expiry per record, even when timestamps tie across buckets.
            if value is None:
                self.expiring_unmeasured.append(expiry)
            else:
                self.expiring_signals.append(expiry)

    def sort_expiries(self):
        self.expiring_signals.sort()
        self.expiring_unmeasured.sort()

    def counts(self, cutoff):
        """Include reports at the cutoff without walking either list again."""
        signals = bisect_left(self.expiring_signals, cutoff)
        missing = bisect_left(self.expiring_unmeasured, cutoff)
        return self.count - signals - missing, self.signal_count - signals


@dataclass(slots=True)
class _Selection:
    """Track the newest chosen report and newest usable signal independently."""

    seen: float = -inf
    tx_dbm: int | None = None
    signal_seen: float = -inf
    signal_dbm: float | None = None
    reports: _ReportCounts = field(default_factory=_ReportCounts)

    def include(self, seen, value, tx_dbm, expiry):
        self.reports.add(value, expiry)
        if seen > self.seen:
            self.seen, self.tx_dbm = seen, tx_dbm
        elif seen == self.seen:
            # Several advertisers can share a timestamp. Never pair one
            # advertiser's TX metadata with another's received signal.
            self.tx_dbm = None
        if value is not None and (
            self.signal_dbm is None
            or seen > self.signal_seen
            or (seen == self.signal_seen and value > self.signal_dbm)
        ):
            self.signal_seen, self.signal_dbm = seen, value


@dataclass(frozen=True, slots=True)
class _AdvertiserPower:
    """Anonymous TX metadata across selected addresses, independent of RSSI."""

    count: int = 0
    low: int = 0
    high: int = 0

    def add(self, level):
        if level is None:
            return self
        if not self.count:
            return _AdvertiserPower(1, level, level)
        return _AdvertiserPower(
            self.count + 1, min(self.low, level), max(self.high, level)
        )

    def apply(self, report):
        if self.count:
            report["advertiser_tx"] = {
                "count": self.count,
                "min_dbm": self.low,
                "max_dbm": self.high,
            }
        else:
            report.pop("advertiser_tx", None)


@dataclass(frozen=True, slots=True)
class _Expiry:
    """Aggregate immediately after the records at seen leave the window."""

    seen: float
    count: int
    signal_count: int
    median_dbm: float | None
    strongest_dbm: float | None
    tx: _AdvertiserPower


def _expiry_schedule(groups):
    """Precompute anonymous aggregates so viewers only need a binary search."""
    if len(groups) == 1 and None in groups:
        return []
    lower, upper = [], []
    count = 0
    peak = None
    tx = _AdvertiserPower()
    schedule = []
    # Records in the newest 20 seconds outlive the 40-second check.
    # Seed with them, then walk older groups backwards so each RSSI is
    # inserted once and the heaps never need arbitrary deletion.
    times = sorted(t for t in groups if t is not None)
    for seen in [None, *reversed(times)]:
        if seen is not None:
            middle = None
            if upper:
                middle = (
                    upper[0] if len(upper) > len(lower) else (upper[0] - lower[0]) / 2
                )
                middle = round(middle, 2)
            schedule.append(
                _Expiry(seen, count, len(lower) + len(upper), middle, peak, tx)
            )
            if seen == times[0]:
                break  # The initial aggregate already includes the oldest batch.
        batch = groups.get(seen, ())
        count += len(batch)
        for signal, tx_dbm in batch:
            tx = tx.add(tx_dbm)
            if signal is None:
                continue
            if peak is None or signal > peak:
                peak = signal
            if len(upper) == len(lower):
                heappush(upper, -heappushpop(lower, -signal))
            else:
                heappush(lower, -heappushpop(upper, signal))
    schedule.reverse()
    return schedule


def _summarize_bluetooth(
    infos,
    scanners,
    now,
    registered,
    *,
    after=None,
    boundary=None,
    groups=None,
    interval_sources=None,
    roster_incomplete=False,
    unmatched=None,
):
    if not scanners:
        return _ble_reading("no_scanner", 0), {}, None, []
    count = 0
    values = []
    interval = []
    tx = _AdvertiserPower()
    latest = {}
    unidentified_at = None
    for index, info in enumerate(_provider_records(infos)):
        if index >= MAX_BLE_RECORDS:
            # Keep positive evidence already seen, not a truncated total or RSSI.
            return _ble_reading("partial", scanners), latest, None, []
        try:
            seen = getattr(info, "time", None)
        except Exception:
            # Without a timestamp the discovery cannot be aged safely.
            raise _BluetoothReadError from None
        if not (
            isinstance(seen, (int, float))
            and not isinstance(seen, bool)
            and now - BLE_AGE_S <= seen <= now
            and (boundary is None or seen > boundary)
        ):
            continue
        # A selected discovery can outlive the backend that supplied its RSSI.
        signal = _optional_ble_field(info, "rssi")
        if signal is not None:
            if not isinstance(signal, (int, float)) or isinstance(signal, bool):
                continue
            # LE advertising reports use 0x7F for unavailable RSSI. Some
            # proxies also use -127 or 0. Keep the discovery and TX metadata.
            if signal in (-127, 0, 0x7F):
                signal = None
            elif not -127 <= signal <= 20:
                continue
        count += 1
        tx_dbm = _cached_tx(info)
        tx = tx.add(tx_dbm)
        expiry = seen if seen < now - (BLE_AGE_S - BLE_CHECK_STALE_S) else None
        if groups is not None:
            groups.setdefault(expiry, []).append((signal, tx_dbm))
        new_signal = signal is not None and after is not None and seen > after
        if signal is not None:
            values.append(signal)
            if new_signal:
                interval.append(signal)
        compare = (
            new_signal
            and interval_sources is not None
            # Complete rosters already bound the set to registered keys
            # plus one unknown. Only unverified sources need a second cap.
            and (not roster_incomplete or len(interval_sources) <= MAX_BLE_SCANNERS)
        )
        if not registered and not compare:
            continue
        source = _scanner_source(info)
        scanner = registered.get(source)
        if source is None and (unidentified_at is None or seen > unidentified_at):
            unidentified_at = seen
        if scanner is not None and scanner.after is not None and seen <= scanner.after:
            scanner = source = None
        # A registered scanner outside the visible group still matches.
        if scanner is None and unmatched is not None:
            unmatched.add(signal, expiry)
        if compare:
            # A selected source can separate intervals without proving registration.
            key = source if scanner is not None or roster_incomplete else None
            interval_sources[key] += 1
        if scanner is not None and scanner.status is not None:
            if source not in latest:
                latest[source] = _Selection()
            latest[source].include(seen, signal, tx_dbm, expiry)
    report = _ble_reading("fresh" if count else "waiting", scanners, count, values)
    tx.apply(report)
    return report, latest, unidentified_at, interval


def bluetooth_summary(infos, scanners, now):
    """Summarize fresh HA discovery records, without returning names or addresses."""
    try:
        return _summarize_bluetooth(infos, scanners, now, {})[0]
    except _BluetoothReadError:
        return _ble_reading("unavailable", None)


def _scanner_source(record):
    """Read the optional source once, even if a backend is unloading."""
    source = _optional_ble_field(record, "source")
    if type(source) is str and 1 <= len(source) <= 128 and source.isprintable():
        return source
    return None


def _scanner_field(scanner, field, allowed, *, nested=None):
    """Optional metadata can disappear independently during a roster change."""
    value = _optional_ble_field(scanner, field)
    if nested:
        value = _optional_ble_field(value, nested)
    token = _optional_ble_field(value, "value", value)
    return token if type(token) is str and token in allowed else None


def _scanner_flag(scanner, field):
    value = _optional_ble_field(scanner, field)
    return value if type(value) is bool else None


def valid_slot_counts(total, free):
    """Zero capacity means no allocation report. Zero free slots is meaningful."""
    return (
        type(total) is int
        and type(free) is int
        and 0 <= free <= total
        and 0 < total <= 0xFFFFFFFF
    )


def valid_connection_attempts(value):
    """A missing counter is distinct from a reported zero."""
    return type(value) is int and 0 <= value <= 0xFFFFFFFF


def _scanner_diagnostic(scanner, name):
    """Read an optional synchronous diagnostic once, without starting tasks."""
    try:
        read = getattr(scanner, name, None)
        if not callable(read) or iscoroutinefunction(read):
            return None
        result = read()
        if iscoroutine(result):
            result.close()
            return None
        return result
    except Exception:
        # A scanner may unload mid-check. Provider errors can contain addresses.
        return None


def _scanner_slots(scanner):
    """Copy only counts from the synchronous scanner diagnostics API."""
    try:
        allocation = _scanner_diagnostic(scanner, "get_allocations")
        if allocation is None:
            return None
        total, free = allocation.slots, allocation.free
    except Exception:
        # A third-party scanner can raise its own errors. Keep other readings
        # and don't log exception text that may contain connected addresses.
        return None
    return (total, free) if valid_slot_counts(total, free) else None


def _scan_state(scanner):
    """Report a connection pause only when both manager fields agree."""
    scanning = _scanner_flag(scanner, "scanning")
    if scanning is None:
        return None
    pauses = _optional_ble_field(scanner, "connecting_count")
    if type(pauses) is int and pauses > 0:
        return None if scanning else "connecting"
    return "scanning" if scanning else "not_scanning"


def _scanner_status(scanner):
    """Read optional diagnostics only for this check's group."""
    connectable = _scanner_flag(scanner, "connectable")
    attempts = (
        _scanner_diagnostic(scanner, "connections_in_progress") if connectable else None
    )
    return _ScannerStatus(
        mode=_scanner_field(scanner, "current_mode", BLE_SCAN_MODES),
        requested_mode=_scanner_field(scanner, "requested_mode", BLE_SCAN_MODES),
        scanner_type=_scanner_field(
            scanner, "details", ("usb", "uart", "remote"), nested="scanner_type"
        ),
        connectable=connectable,
        slots=_scanner_slots(scanner) if connectable else None,
        attempts=attempts if valid_connection_attempts(attempts) else None,
        scan_state=_scan_state(scanner),
    )


class BluetoothCache:
    """Keep an aggregate and anonymous scanner diagnostics, never scanner objects."""

    def __init__(self, *, enabled):
        self._enabled = enabled
        self._alias_key = token_bytes(16)
        self._epoch = observation_clock.suspend_epoch()
        self.clear()

    def clear(self):
        self._checked: float | None = None
        self._expiries: list[_Expiry] = []
        self._through: float | None = None
        self._history = deque(maxlen=BLE_HISTORY_ROWS)
        self._signal_sources = None
        self._roster_checked: float | None = None
        self._confirmed_sources: set[bytes] = set()
        self._scanner_revision: str | None = None
        self._next_group = 0
        self._aliases: dict[bytes, _ScannerAlias] = {}
        self._scanners: list[tuple[_Scanner, _Selection | None]] = []
        self._scanner_state: str | None = None
        self._unidentified_at: float | None = None
        self._unmatched: _ReportCounts | None = None
        self._report = {
            "state": "not_setup" if self._enabled else "disabled",
            "count": None,
            "scanners": None,
        }

    def _source_key(self, source):
        return blake2b(source.encode(), key=self._alias_key, digest_size=16).digest()

    def _inventory(self, inventory, scanners, steady):
        # A bounded, materialized list can rotate even during registration
        # changes. The independent count still gates claims of completeness.
        rotate = (
            type(inventory) in (list, tuple)
            and MAX_BLE_SCANNERS < len(inventory) <= MAX_BLE_ROSTER
        )
        limit = len(inventory) if rotate else MAX_BLE_SCANNERS
        if rotate:
            inventory = tuple(inventory)
        candidates = {}
        statuses = {}
        seen = set()
        partial = False
        for index, scanner in enumerate(_provider_records(inventory)):
            if index >= limit:
                partial = True
                break
            source = _scanner_source(scanner)
            if source is None:
                partial = True
                continue
            if source in seen:
                candidates.pop(source, None)
                partial = True
                continue
            seen.add(source)
            candidates[source] = (self._source_key(source), index)
            if not rotate:
                # A streaming provider can reuse its object on the next step.
                statuses[source] = _scanner_status(scanner)

        partial = partial or len(candidates) != scanners
        # Never release missing aliases on an incomplete roster.
        keys = {key for key, _ in candidates.values()}
        aliases = {
            key: alias for key, alias in self._aliases.items() if partial or key in keys
        }
        occupied = {alias.slot for alias in aliases.values()}
        capacity = MAX_BLE_ROSTER if rotate and partial else limit
        slots = iter(slot for slot in range(1, capacity + 1) if slot not in occupied)
        members = {}
        for source, (key, _) in candidates.items():
            if key not in aliases:
                slot = next(slots, None)
                if slot is None:
                    continue
                aliases[key] = _ScannerAlias(slot, self._roster_checked)
            members[source] = aliases[key]

        group = {}
        next_group = 0
        if rotate and members:
            # Sort by anonymous slot, not the manager's enumeration order.
            ordered = sorted(members, key=lambda source: members[source].slot)
            groups = (len(ordered) + MAX_BLE_SCANNERS - 1) // MAX_BLE_SCANNERS
            number = self._next_group % groups
            start = number * MAX_BLE_SCANNERS
            next_group = (number + 1) % groups
            if not partial:
                group = {"scanner_group": number + 1, "scanner_groups": groups}
            elif scanners == limit:
                # Older panels must still see an incomplete check. Never
                # publish a denominator when the roster and count disagree.
                group = {
                    "scanner_partial_group": number + 1,
                    "scanner_identified": len(ordered),
                }
            for source in ordered[start : start + MAX_BLE_SCANNERS]:
                statuses[source] = _scanner_status(inventory[candidates[source][1]])

        # Off-page identities still participate in signal continuity and
        # replacement checks, without retaining any scanner object.
        registered = {}
        for source, alias in members.items():
            status = statuses.get(source)
            kind = status.scanner_type if status else None
            if kind is not None and kind != alias.scanner_type:
                key = candidates[source][0]
                after = alias.after
                if alias.scanner_type is not None:
                    # The cache and registration list have no shared generation.
                    # A different transport makes even this check's records
                    # ambiguous. Keep the aggregate, but wait for a later report.
                    after = steady if after is None else max(after, steady)
                    if key in self._confirmed_sources:
                        # A partial roster cannot publish a revision. Remember
                        # the break even if this type is absent on the next pass.
                        self._scanner_revision = None
                alias = aliases[key] = _ScannerAlias(alias.slot, after, kind)
            registered[source] = _Scanner(alias.slot, alias.after, status)
        self._aliases = aliases
        if not partial:
            # One random label for the whole registration set. Keep the existing
            # bounded keys private, even when a slot is reused between polls.
            if keys != self._confirmed_sources or self._scanner_revision is None:
                self._confirmed_sources = keys
                self._scanner_revision = token_bytes(8).hex()
            group["scanner_revision"] = self._scanner_revision
            self._roster_checked = steady
        if rotate or not partial:
            self._next_group = next_group
        return registered, "partial" if partial else None, group

    def _begin_check(self):
        epoch = observation_clock.suspend_epoch()
        if self._epoch != epoch:
            self._epoch = epoch
            self._history.clear()
            self._checked = None
        return observation_clock.suspend_epoch.boundary

    def _current(self, steady):
        return (
            self._checked is not None
            and 0 <= steady - self._checked < BLE_CHECK_STALE_S
            and self._epoch == observation_clock.suspend_epoch()
        )

    def record(
        self, infos, *, scanners, at, steady, scanner_inventory=None, scanner_state=None
    ):
        if not self._enabled:
            return
        boundary = self._begin_check()
        registered = {}
        group = None
        if not scanners:
            self._next_group = 0
            self._aliases.clear()
            self._confirmed_sources.clear()
            self._scanner_revision = None
            self._roster_checked = steady
            scanner_state = None
        elif scanner_inventory is None:
            scanner_state = scanner_state or "unsupported"
        else:
            try:
                registered, scanner_state, group = self._inventory(
                    scanner_inventory, scanners, steady
                )
            except _BluetoothReadError:
                scanner_state = "unavailable"
        groups = {None: []}
        sources = Counter()
        unmatched = _ReportCounts() if registered and scanner_state is None else None
        try:
            report, latest, self._unidentified_at, interval = _summarize_bluetooth(
                infos,
                scanners,
                steady,
                registered,
                after=self._through,
                boundary=boundary,
                groups=groups,
                interval_sources=sources,
                roster_incomplete=scanner_state is not None,
                unmatched=unmatched,
            )
        except _BluetoothReadError:
            self.unavailable(at, steady)
            return
        self._expiries = _expiry_schedule(groups) if report["state"] == "fresh" else []
        if (
            boundary is not None
            and steady - boundary <= BLE_AGE_S
            and report["state"] in _COMPLETE_BLE
        ):
            report["window_reset"] = True
            if report["state"] == "waiting":
                report["count"] = None
        # Collapse an oversized set to unknown instead of comparing an arbitrary
        # prefix. Only bounded, per-runtime keys survive this cache pass.
        if scanner_state is not None and len(sources) > MAX_BLE_SCANNERS:
            sources = Counter({None: len(interval)})
        keys = frozenset(self._source_key(s) if s else None for s in sources)
        self._record_interval(
            report["state"],
            at,
            steady,
            interval,
            keys,
            complete_roster=scanner_state is None,
            unmatched=sources[None],
        )
        # Reuse the aggregate's expiry boundaries. At most MAX_BLE_RECORDS
        # timestamps across named and unmatched reports, sorted once for all viewers.
        self._unmatched = None
        if (
            unmatched
            and unmatched.count
            and report["state"] == "fresh"
            and not report.get("window_reset")
        ):
            unmatched.sort_expiries()
            self._unmatched = unmatched
        for selection in latest.values():
            selection.reports.sort_expiries()
        self._scanners = sorted(
            (
                (row, latest.get(source))
                for source, row in registered.items()
                if row.status is not None
            ),
            key=lambda item: item[0].slot,
        )
        if group:
            report.update(group)
        self._scanner_state = scanner_state
        self._report = {**report, "measured_at": at}
        self._checked = steady

    def _record_interval(
        self,
        state,
        at,
        steady,
        values,
        sources=None,
        *,
        complete_roster=False,
        unmatched=0,
    ):
        """Store one anonymous point or an explicit gap between complete checks."""
        previous = self._checked
        previous_state = self._report["state"]
        previous_sources, self._signal_sources = self._signal_sources, None
        # Never lower the exclusion boundary, even during a clock discontinuity.
        if self._through is None or steady > self._through:
            self._through = steady
        if previous is None or state not in _COMPLETE_BLE:
            self._history.clear()
            return
        elapsed = steady - previous
        wall_elapsed = at - self._report["measured_at"]
        if elapsed <= 0 or wall_elapsed <= 0 or abs(wall_elapsed - elapsed) > 2:
            self._history.clear()
            return
        if elapsed >= BLE_CHECK_STALE_S:
            self._history.clear()
        while self._history and steady - self._history[0][0] >= BLE_HISTORY_S:
            self._history.popleft()
        point = {"at": at}
        if values and elapsed <= BLE_INTERVAL_MAX_S and previous_state in _COMPLETE_BLE:
            point.update(count=len(values), **_signal_stats(values))
            if complete_roster and sources:
                if unmatched:
                    point["unmatched_reports"] = unmatched
                else:
                    point["contributing_scanners"] = len(sources)
            # Compare only adjacent signal points. Slots can be reused after removal.
            if (
                self._history
                and previous_sources is not None
                and previous_sources != sources
            ):
                point["scanner_changed"] = True
            self._signal_sources = sources
        self._history.append((steady, point))

    def signal_history(self, steady):
        """Release independent copies only while the cache check is current."""
        if not self._current(steady):
            return []
        return [
            row.copy() for end, row in self._history if steady - end < BLE_HISTORY_S
        ]

    def unavailable(self, at, steady):
        if not self._enabled:
            return
        self._begin_check()
        self._record_interval("unavailable", at, steady, [])
        self._scanners = []
        self._expiries = []
        self._unidentified_at = None
        self._unmatched = None
        self._scanner_state = "unavailable"
        self._report = {**_ble_reading("unavailable", None), "measured_at": at}
        self._checked = steady

    def scanner_paths(self, steady):
        if self._checked is None:
            return []
        elapsed = steady - self._checked
        continuous = elapsed >= 0 and self._epoch == observation_clock.suspend_epoch()
        check_age = elapsed if continuous else None
        stale = not continuous or elapsed >= BLE_CHECK_STALE_S
        stamp = {"at": self._report["measured_at"], "check_age_s": check_age}
        rows = []
        # A missing source can belong to any scanner, but only until it expires.
        incomplete = self._report["state"] == "partial" or (
            self._unidentified_at is not None
            and self._unidentified_at >= steady - BLE_AGE_S
        )
        counts_known = (
            not stale
            and not incomplete
            and self._scanner_state is None
            and not self._report.get("window_reset")
        )
        for scanner, selection in self._scanners:
            row = {"source": f"BLE scanner {scanner.slot}", **stamp}
            if stale:
                row["state"] = "stale"
            else:
                if (
                    selection is not None
                    and steady - BLE_AGE_S <= selection.seen <= steady
                ):
                    row.update(state="reported", selected_age_s=steady - selection.seen)
                    if not incomplete:
                        if selection.signal_seen == selection.seen:
                            row["selected_dbm"] = selection.signal_dbm
                        elif (
                            counts_known and selection.signal_seen >= steady - BLE_AGE_S
                        ):
                            # A different advertiser may have supplied this reading.
                            row["earlier_signal_dbm"] = selection.signal_dbm
                            row["earlier_signal_age_s"] = steady - selection.signal_seen
                        if selection.tx_dbm is not None and self._scanner_state is None:
                            row["cached_tx_dbm"] = selection.tx_dbm
                else:
                    row["state"] = "partial" if incomplete else "no_selected"
                if counts_known:
                    row["selected_count"], row["selected_signal_count"] = (
                        selection.reports.counts(steady - BLE_AGE_S)
                        if selection is not None
                        else (0, 0)
                    )
                status = scanner.status
                if status.mode is not None:
                    row["mode"] = status.mode
                if status.requested_mode is not None:
                    row["requested_mode"] = status.requested_mode
                if status.scanner_type is not None:
                    row["scanner_type"] = status.scanner_type
                if status.connectable is not None:
                    row["connectable"] = status.connectable
                if status.slots is not None:
                    row["connection_slots"], row["free_slots"] = status.slots
                if status.attempts is not None:
                    row["connection_attempts"] = status.attempts
                if status.scan_state is not None:
                    row["scan_state"] = status.scan_state
            rows.append(row)
        # A group limits the rows on screen, not source attribution. Keep
        # the partial marker for clients that do not understand groups.
        marker = "partial" if "scanner_group" in self._report else self._scanner_state
        if marker:
            rows.append(
                {
                    "source": None,
                    "state": "stale" if stale else marker,
                    **stamp,
                }
            )
        return rows

    def _expired_groups(self, steady):
        # At exactly 60 seconds the record is still eligible.
        return bisect_left(
            self._expiries, steady - BLE_AGE_S, key=lambda group: group.seen
        )

    def count_update(self, steady):
        """Return the count and next monotonic publication deadline for HA."""
        count = self.snapshot(steady)["count"]
        if count is None:
            return None, None
        deadline = self._checked + BLE_CHECK_STALE_S
        if self._expiries:
            index = self._expired_groups(steady)
            if index < len(self._expiries):
                # Multiple advertisers can expire within milliseconds. Coalesce
                # intermediate writes at whole seconds, but do not delay zero.
                first = self._expiries[index].seen + BLE_AGE_S
                last = self._expiries[-1]
                deadline = min(deadline, floor(first) + 1)
                if last.count == 0:
                    deadline = min(deadline, nextafter(last.seen + BLE_AGE_S, inf))
        return count, deadline

    def activity_counts(self, steady):
        """Take both anonymous counts from the same expiring address window."""
        report = self.snapshot(steady)
        point = {"ble": report["count"]}
        if report["count"] is not None:
            point["ble_signals"] = report["signal_count"]
        if report.get("window_reset"):
            point["ble_reset"] = True
        return point

    def snapshot(self, steady):
        """Return all counts for the same instant without updating the cached report."""
        if self._checked is not None and not self._current(steady):
            return {
                "state": "stale",
                "count": None,
                "scanners": None,
                "measured_at": self._report["measured_at"],
            }
        report = self._report
        if self._expiries:
            index = self._expired_groups(steady)
            if index:
                window = self._expiries[index - 1]
                report = {
                    **self._report,
                    "state": "fresh" if window.count else "waiting",
                    "count": window.count,
                    "signal_count": window.signal_count,
                    "median_dbm": window.median_dbm,
                    "strongest_dbm": window.strongest_dbm,
                }
                window.tx.apply(report)
        if self._unmatched:
            count, signals = self._unmatched.counts(steady - BLE_AGE_S)
            if count:
                if report is self._report:
                    report = report.copy()
                report.update(unmatched_count=count, unmatched_signal_count=signals)
        return report
