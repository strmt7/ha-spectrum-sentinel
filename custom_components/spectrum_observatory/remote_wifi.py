"""Validation and freshness of optional Wi-Fi observation relays."""

import re
from dataclasses import dataclass

from . import observation_clock
from .measurements import MAX_SOURCES, SOURCE_ID, RetiredSources, remaining_lifetime
from .measurements import bounded_number as _number
from .nl80211 import (
    BSS_FLAGS,
    CHANNEL_WIDTHS,
    MAX_CHAINS,
    MAX_MLO_LINKS,
    MAX_SAFE_COUNTER,
    MAX_SURVEY_CHANNELS,
    NUM_TIDS,
    RATE_WIDTHS,
    TID_COUNTERS,
    channel_centers,
    channel_puncturing,
    s1g_channel,
    valid_guard,
    valid_rate_mode,
    valid_short_gi,
    valid_tones,
    valid_tx_level,
)
from .observations import (
    _IFACE,
    BUSY_ISSUES,
    CHANNEL_INTERVALS,
    MAX_INTERFACES,
    SURVEY_ISSUES,
    WIFI_AGE_MS,
    WIFI_BACKENDS,
    _wifi_reading,
    cache_contributors,
    cache_omissions,
    channel_revisions,
    iw_offset_conflict,
    stale_wifi_reading,
    survey_interval,
    tx_rows,
    valid_duration,
    valid_radio_times,
    valid_tx_queue,
    wifi_channel,
)
from .wifi_link import LINK_STALE_S, STATION_EXTENSIONS, STATION_GROUPS, STATION_RANGES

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


def _tx_levels(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_MLO_LINKS:
        raise ValueError("Invalid transmit levels")
    levels = {}
    for row in raw:
        if not isinstance(row, dict) or not valid_tx_level(row.get("mbm")):
            raise ValueError("Invalid transmit level")
        link = row.get("link")
        if len(raw) == 1 and set(row) == {"mbm"}:
            return [{"mbm": row["mbm"]}]
        if (
            set(row) != {"link", "mbm"}
            or type(link) is not int
            or not 0 <= link < MAX_MLO_LINKS
            or link in levels
        ):
            raise ValueError("Invalid transmit link")
        levels[link] = row["mbm"]
    return tx_rows(sorted(levels.items()))


def _reported_links(raw, backend, interface):
    """Preserve enumerated link IDs independently of optional radio settings."""
    if (
        backend not in WIFI_BACKENDS
        or not isinstance(raw, list)
        or not 1 <= len(raw) <= MAX_MLO_LINKS
        or any(type(i) is not int or not 0 <= i < MAX_MLO_LINKS for i in raw)
        or len(set(raw)) != len(raw)
    ):
        raise ValueError("Invalid Wi-Fi link list")
    for field in ("operating_channels", "tx_levels"):
        if any(row.get("link") not in raw for row in interface.get(field, ())):
            raise ValueError("Wi-Fi setting outside reported links")
    return sorted(raw)


def _channel_layouts(item, interface, backend):
    """Accept at most one layout per reported operating link across all lists."""
    remaining = {
        row.get("link"): row for row in interface.get("operating_channels", [])
    }
    for field in ("puncturing", "channel_centers", "s1g_channels"):
        if field not in item:
            continue
        raw = item[field]
        if not isinstance(raw, list) or not 1 <= len(raw) <= len(remaining):
            raise ValueError("Invalid Wi-Fi channel layout count")
        result = []
        for layout in raw:
            if not isinstance(layout, dict) or (
                "link" in layout and type(layout["link"]) is not int
            ):
                raise ValueError("Invalid Wi-Fi channel layout link")
            row = remaining.pop(layout.get("link"), None)
            if not row:
                raise ValueError("Missing or repeated Wi-Fi channel layout link")
            frequency, width = row["frequency_mhz"], row.get("width_mhz")
            if field == "s1g_channels":
                if (
                    backend != "nl80211"
                    or layout.keys() - {"link", "center_khz", "primary_2mhz"}
                    or ("primary_2mhz" in layout and layout["primary_2mhz"] is not True)
                    or not s1g_channel(
                        frequency,
                        width,
                        layout.get("center_khz"),
                        layout.get("primary_2mhz", False),
                    )
                ):
                    raise ValueError("Invalid S1G channel")
                result.append(dict(layout))
            elif field == "puncturing":
                if layout.keys() - {
                    "link",
                    "center_mhz",
                    "bitmap",
                } or not channel_puncturing(
                    frequency, width, layout.get("center_mhz"), layout.get("bitmap")
                ):
                    raise ValueError("Invalid Wi-Fi puncturing pattern")
                result.append(dict(layout))
            else:
                values = layout.get("centers_mhz")
                if (
                    layout.keys() - {"link", "centers_mhz"}
                    or not isinstance(values, list)
                    or not channel_centers(frequency, width, values)
                ):
                    raise ValueError("Invalid Wi-Fi channel centers")
                result.append({**layout, "centers_mhz": list(values)})
        interface[field] = result


def _operating_channels(raw, backend, levels):
    if (
        backend not in WIFI_BACKENDS
        or not isinstance(raw, list)
        or not 1 <= len(raw) <= MAX_MLO_LINKS
    ):
        raise ValueError("Invalid operating channel report")
    linked = "link" in levels[0] if levels else len(raw) > 1
    rows = {}
    for item in raw:
        if not isinstance(item, dict) or item.keys() - {
            "link",
            "frequency_mhz",
            "width_mhz",
        }:
            raise ValueError("Invalid operating channel")
        frequency = _frequency(item)
        if backend == "iw" and type(frequency) is not int:
            raise ValueError("Invalid iw channel precision")
        row = {"frequency_mhz": frequency}
        if "width_mhz" in item:
            width = item["width_mhz"]
            if width != "80+80" and (
                type(width) is not int or width not in CHANNEL_WIDTHS
            ):
                raise ValueError("Invalid channel width")
            row["width_mhz"] = width
        if "link" in item:
            link = item["link"]
            if (
                (levels and not linked)
                or type(link) is not int
                or not 0 <= link < MAX_MLO_LINKS
                or link in rows
            ):
                raise ValueError("Invalid operating link")
            row["link"] = link
            rows[link] = row
        elif linked or len(raw) != 1:
            raise ValueError("Mixed operating channel scopes")
        else:
            return [row]
    return [rows[link] for link in sorted(rows)]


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


_NO_INTERVAL = {"unknown_identity", "channel_changed", "gap", "no_active_time"}


def _survey_frequency(row, backend):
    frequency = _frequency(row)
    if backend == "iw" and not isinstance(frequency, int):
        raise ValueError("Imprecise Wi-Fi survey frequency")
    return frequency


def _survey_group(raw, backend, field):
    """Validate one complete group without guessing the order of its frequencies."""
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_SURVEY_CHANNELS:
        raise ValueError("Invalid Wi-Fi survey channels")
    rows = {}
    reported = False
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError("Invalid Wi-Fi survey entry")
        frequency = _survey_frequency(row, backend)
        if frequency in rows:
            raise ValueError("Ambiguous Wi-Fi survey frequency")
        item = {"frequency_mhz": frequency}
        if field == "airtime_by_channel":
            if row.keys() - {"frequency_mhz"} - CHANNEL_INTERVALS.keys():
                raise ValueError("Invalid channel airtime fields")
            times = _airtime_fields(row, backend)
            item.update(times)
            reported |= bool(times)
        elif field == "noise_by_channel":
            if row.keys() != {"frequency_mhz", "noise_dbm"}:
                raise ValueError("Invalid channel noise fields")
            value = row["noise_dbm"]
            item["noise_dbm"] = (
                None if value is None else _number(value, -127, 0, "noise_dbm")
            )
            reported |= value is not None
        elif row.keys() == {"frequency_mhz", "busy_issue"}:
            issue = row["busy_issue"]
            if not isinstance(issue, str) or issue not in BUSY_ISSUES | {"no_reading"}:
                raise ValueError("Invalid channel timing status")
            item["busy_issue"] = issue
            reported |= issue != "no_reading"
        elif row.keys() == {"frequency_mhz", "active_ms", "busy_ms"} and valid_duration(
            row["active_ms"], row["busy_ms"]
        ):
            item.update(active_ms=row["active_ms"], busy_ms=row["busy_ms"])
            reported = True
        else:
            raise ValueError("Invalid channel timing fields")
        rows[frequency] = item
    if not reported:
        raise ValueError("Missing channel readings")
    return [rows[f] for f in sorted(rows)]


def _survey(raw, *, backend=None):
    if not isinstance(raw, list) or len(raw) > 1:
        raise ValueError("Invalid operating-channel survey")
    if not raw:
        return []
    row = raw[0]
    if not isinstance(row, dict):
        raise ValueError("Invalid operating-channel frequency")
    frequency = _survey_frequency(row, backend)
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
    if "busy_issue" in row:
        issue = row["busy_issue"]
        if (
            clean["busy_pct"] is not None
            or not isinstance(issue, str)
            or issue not in BUSY_ISSUES
            or (
                any(group in row for group in CHANNEL_INTERVALS)
                and issue in _NO_INTERVAL
            )
        ):
            raise ValueError("Invalid Wi-Fi busy time explanation")
        clean["busy_issue"] = issue
    clean.update(_airtime_fields(row, backend, clean.get("active_ms")))
    return [clean]


def _airtime_fields(row, backend, active=None):
    """Check all channel timers against the same active duration."""
    if "channel_scan_ms" in row and backend != "nl80211":
        raise ValueError("Channel scan time requires native survey data")
    clean = {}
    for group, fields in CHANNEL_INTERVALS.items():
        if group not in row:
            continue
        times = row[group]
        if (
            not isinstance(times, dict)
            or not times.keys() <= ({"active"} | fields)
            or not times.keys() & fields
        ):
            raise ValueError("Invalid Wi-Fi airtime fields")
        if active is None:
            active = times.get("active")
        if (
            type(times.get("active")) is not int
            or active != times["active"]
            or any(
                not valid_duration(active, times[key]) for key in fields if key in times
            )
        ):
            raise ValueError("Invalid Wi-Fi airtime interval")
        if backend == "iw" and "bss_rx" in times:
            raise ValueError("Local BSS time requires native survey data")
        clean[group] = dict(times)
    return clean


def _survey_groups(item, backend, channels, survey):
    groups = {}
    frequencies = [row["frequency_mhz"] for row in survey]
    for field in ("noise_by_channel", "busy_by_channel", "airtime_by_channel"):
        if field not in item:
            continue
        if backend not in WIFI_BACKENDS or survey or "survey_issue" in item:
            raise ValueError("Conflicting Wi-Fi survey data")
        group = _survey_group(item[field], backend, field)
        centers = [row["frequency_mhz"] for row in group]
        if frequencies and centers != frequencies:
            raise ValueError("Inconsistent Wi-Fi survey frequencies")
        frequencies = centers
        groups[field] = group
    if (
        backend == "iw"
        and frequencies
        and any(
            iw_offset_conflict(frequencies, row["frequency_mhz"]) for row in channels
        )
    ):
        raise ValueError("Imprecise Wi-Fi survey frequency")
    if "busy_by_channel" in groups and "airtime_by_channel" in groups:
        for busy, times in zip(
            groups["busy_by_channel"], groups["airtime_by_channel"], strict=True
        ):
            for key in CHANNEL_INTERVALS.keys() & times.keys():
                if busy.get("busy_issue") in _NO_INTERVAL or (
                    "active_ms" in busy and busy["active_ms"] != times[key]["active"]
                ):
                    raise ValueError("Conflicting Wi-Fi channel intervals")
    return groups


_LEVELS = {"signal_dbm", "signal_avg_dbm"}
_SIGNALS = _LEVELS | {"ack_dbm", "ack_avg_dbm", "beacon_avg_dbm"}
_TOTALS = {"tx_retries", "tx_failed"}
_DELTAS = {"retry_delta", "failed_delta"}
_COUNTS = _TOTALS | _DELTAS | {"inactive_ms"}


def _chain_rows(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_CHAINS:
        raise ValueError("Invalid receive chains")
    seen = set()
    for chain in raw:
        if not isinstance(chain, dict) or not chain.keys() <= _LEVELS | {"index"}:
            raise ValueError("Unexpected receive chain fields")
        index = chain.get("index")
        levels = [chain[key] for key in _LEVELS if chain.get(key) is not None]
        if (
            type(index) is not int
            or not 0 <= index < MAX_CHAINS
            or index in seen
            or not levels
            or any(
                type(value) is not int or not -128 <= value <= 127 for value in levels
            )
        ):
            raise ValueError("Invalid receive chain")
        seen.add(index)
    return [dict(chain) for chain in raw]


def _station_tid_stats(raw):
    """Admit only distinct traffic IDs with at least one exact count."""
    if not isinstance(raw, list) or not 1 <= len(raw) <= NUM_TIDS + 1:
        raise ValueError("Invalid traffic ID list")
    rows = {}
    for item in raw:
        if not isinstance(item, dict) or len(item) < 2:
            raise ValueError("Missing traffic counts")
        tid = item.get("tid")
        if type(tid) is not int or not 0 <= tid <= NUM_TIDS or tid in rows:
            raise ValueError("Invalid traffic ID")
        for key, value in item.items():
            if key != "tid" and (
                key not in TID_COUNTERS.values()
                or type(value) is not int
                or not 0 <= value <= MAX_SAFE_COUNTER
            ):
                raise ValueError("Invalid traffic count")
        rows[tid] = dict(item)
    return [rows[tid] for tid in sorted(rows)]


def _cached_ap(raw):
    """Validate the saved access point levels independently of station signals."""
    if (
        not isinstance(raw, dict)
        or not raw.keys() <= {"age_ms", "signal_mbm", "score", "chains"}
        or type(raw.get("age_ms")) is not int
        or not 0 <= raw["age_ms"] <= WIFI_AGE_MS
        or len(raw) < 2
        or ("signal_mbm" in raw and "score" in raw)
    ):
        raise ValueError("Invalid cached access point")
    result = {"age_ms": raw["age_ms"]}
    for key, low, high in (("signal_mbm", -12700, -1), ("score", 0, 100)):
        if key in raw:
            if type(raw[key]) is not int or not low <= raw[key] <= high:
                raise ValueError("Invalid cached access point level")
            result[key] = raw[key]
    if "chains" in raw:
        chains = _chain_rows(raw["chains"])
        if any(chain.keys() != {"index", "signal_dbm"} for chain in chains):
            raise ValueError("Invalid cached access point chain")
        result["chains"] = sorted(chains, key=lambda chain: chain["index"])
    return result


def _station_row(row):
    fields = (
        _SIGNALS | _COUNTS | {"id", "state", "interval_reason", "window_s", "chains"}
    )
    if not isinstance(row, dict) or not row.keys() <= fields:
        raise ValueError("Unexpected station fields")
    name = row.get("id")
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"radio-[1-9][0-9]{0,9}", name)
        or int(name[6:]) > 0x7FFFFFFF
    ):
        raise ValueError("Invalid station alias")
    state = row.get("state")
    metrics = {
        k: v for k, v in row.items() if k not in ("id", "state") and v is not None
    }
    if state != "reported":
        if metrics or state not in (
            "no_metrics",
            "no_association",
            "ambiguous",
            "unavailable",
        ):
            raise ValueError("Invalid station state")
        return {"id": name, "state": state}
    for key in metrics.keys() & (_SIGNALS | _COUNTS):
        low, high = (-128, 127) if key in _SIGNALS else (0, 0xFFFFFFFF)
        if type(metrics[key]) is not int or not low <= metrics[key] <= high:
            raise ValueError("Invalid station reading")
    if "chains" in metrics:
        metrics["chains"] = _chain_rows(metrics["chains"])
    if not metrics.keys() & (_SIGNALS | _TOTALS | {"chains", "inactive_ms"}):
        raise ValueError("Missing station readings")
    reason = metrics.get("interval_reason")
    if metrics.keys() & _DELTAS:
        pairs = (("retry_delta", "tx_retries"), ("failed_delta", "tx_failed"))
        if reason is not None or any(
            delta in metrics and metrics[delta] > metrics.get(total, -1)
            for delta, total in pairs
        ):
            raise ValueError("Invalid transmit delta")
        window = _number(metrics.get("window_s"), 0, LINK_STALE_S, "window_s")
        if not 0 < window < LINK_STALE_S:
            raise ValueError("Invalid transmit interval")
    elif (
        "window_s" in metrics
        or reason
        not in (
            "baseline",
            "no_counters",
            "unknown_identity",
            "gap",
            "changed",
            "reset",
        )
        or (reason == "no_counters") != _TOTALS.isdisjoint(metrics)
    ):
        raise ValueError("Invalid transmit baseline")
    return {"id": name, "state": state, **metrics}


def _interface_total(data, key, rows):
    if key not in data:
        return None
    total = data[key]
    if (
        type(total) is not int
        or len(rows) != MAX_INTERFACES
        or not MAX_INTERFACES < total <= 0x7FFFFFFF
    ):
        raise ValueError("Invalid Wi-Fi interface total")
    return total


def _station_counters(raw, fields):
    keys = {key for field in fields for key in (field.total, field.delta) if key}
    if not isinstance(raw, dict) or not raw.keys() <= keys | {
        "window_s",
        "interval_reason",
    }:
        raise ValueError("Invalid station counter fields")
    if not any(field.total in raw for field in fields):
        raise ValueError("Missing station counters")
    for field in fields:
        if field.total in raw:
            value = raw[field.total]
            if type(value) is not int or not 0 <= value <= field.maximum:
                raise ValueError("Invalid station counter")
        if (
            field.delta is None
            and field.total in raw
            and field.total.removesuffix("32") in raw
        ):
            raise ValueError("Conflicting byte counters")
        if field.delta and field.delta in raw:
            delta = raw[field.delta]
            if type(delta) is not int or not 0 <= delta <= raw.get(field.total, -1):
                raise ValueError("Invalid station counter delta")
    if not any(field.delta and field.total in raw for field in fields):
        if raw.get("interval_reason") != "totals_only" or "window_s" in raw:
            raise ValueError("Invalid short byte counter interval")
    elif any(field.delta and field.delta in raw for field in fields):
        window = _number(raw.get("window_s"), 0, LINK_STALE_S, "window_s")
        if "interval_reason" in raw or not 0 < window < LINK_STALE_S:
            raise ValueError("Invalid station counter interval")
    elif "window_s" in raw or raw.get("interval_reason") not in (
        "baseline",
        "unknown_identity",
        "gap",
        "changed",
        "reset",
    ):
        raise ValueError("Invalid station counter baseline")
    return dict(raw)


def _station_rates(raw, *, coding_only):
    """Keep numeric rates distinct from format-only observations."""
    if not isinstance(raw, dict) or not raw or not raw.keys() <= {"rx", "tx"}:
        raise ValueError("Invalid station rates")
    rates = {}
    for direction, fields in raw.items():
        if not isinstance(fields, dict) or not fields.keys() <= {
            "rate_100kbps",
            "width_mhz",
            "mode",
            "mcs",
            "streams",
        }:
            raise ValueError("Unexpected rate fields")
        rate = fields.get("rate_100kbps")
        if coding_only:
            if "rate_100kbps" in fields or "mode" not in fields:
                raise ValueError("Expected coding without a bitrate")
        elif type(rate) is not int or not 1 <= rate <= 0xFFFFFFFF:
            raise ValueError("Invalid station bitrate")
        if "width_mhz" in fields and (
            type(fields["width_mhz"]) is not int
            or fields["width_mhz"] not in RATE_WIDTHS
        ):
            raise ValueError("Invalid rate width")
        if fields.keys() & {"mode", "mcs", "streams"} and (
            ("streams" in fields and fields["streams"] is None)
            or not valid_rate_mode(
                fields.get("mode"),
                fields.get("mcs"),
                fields.get("streams"),
                fields.get("width_mhz"),
                coding_only=coding_only,
            )
        ):
            raise ValueError("Invalid station rate coding")
        rates[direction] = dict(fields)
    return rates


def _station_modulation(raw, row):
    """Match the extra fields to the same radio and direction in this frame."""
    if not isinstance(raw, dict) or not raw or not raw.keys() <= {"rx", "tx"}:
        raise ValueError("Invalid station modulation")
    result = {}
    for direction, fields in raw.items():
        rate = row.get("rates", {}).get(direction) or row.get("coding", {}).get(
            direction
        )
        if not rate or "mode" not in rate:
            raise ValueError("Missing station rate format")
        if (
            not isinstance(fields, dict)
            or not fields
            or not fields.keys() <= {"short_gi", "guard_ns", "ru_tones"}
        ):
            raise ValueError("Unexpected station modulation fields")
        mode = rate["mode"]
        if "short_gi" in fields and not valid_short_gi(mode, fields["short_gi"]):
            raise ValueError("Invalid short guard")
        if "guard_ns" in fields and not valid_guard(mode, fields["guard_ns"]):
            raise ValueError("Invalid guard interval")
        options = dict(fields)
        if "ru_tones" in fields:
            tones = fields["ru_tones"]
            if (
                "width_mhz" in rate
                or not isinstance(tones, list)
                or not 1 <= len(tones) <= 4
                or not all(type(t) is int for t in tones)
                or not valid_tones(mode, rate["mcs"], tuple(tones))
            ):
                raise ValueError("Invalid resource unit allocation")
            options["ru_tones"] = list(tones)
        result[direction] = options
    return result


def _attach_station_extensions(station, data):
    if station is None:
        raise ValueError("Missing station report")
    by_id = {row["id"]: row for row in station["links"]}
    for name in STATION_EXTENSIONS:
        key = "station_" + name
        if key not in data:
            continue
        groups = data[key]
        if not isinstance(groups, dict) or not 1 <= len(groups) <= MAX_INTERFACES:
            raise ValueError("Invalid station extension")
        for alias, raw in groups.items():
            row = by_id.get(alias)
            if name == "link_revision":
                if (
                    row is None
                    or row["state"] == "ambiguous"
                    or type(raw) is not int
                    or not 1 <= raw <= MAX_SAFE_COUNTER
                    or any(other.get(name) == raw for other in by_id.values())
                ):
                    raise ValueError("Invalid link revision")
                row[name] = raw
                continue
            if row is None or row["state"] not in ("reported", "no_metrics"):
                raise ValueError("No matching station for extension")
            if name in STATION_RANGES:
                minimum, maximum, label = STATION_RANGES[name]
                if type(raw) is not int or not minimum <= raw <= maximum:
                    raise ValueError(f"Invalid station {label}")
                row[name] = raw
            elif name == "tid_stats":
                row[name] = _station_tid_stats(raw)
            elif name == "cached_ap":
                row[name] = _cached_ap(raw)
            elif name == "bss_flags":
                if (
                    not isinstance(raw, list)
                    or not 1 <= len(raw) <= len(BSS_FLAGS)
                    or any(
                        not isinstance(flag, str) or flag not in BSS_FLAGS.values()
                        for flag in raw
                    )
                    or len(set(raw)) != len(raw)
                ):
                    raise ValueError("Invalid station Wi-Fi options")
                row[name] = [flag for flag in BSS_FLAGS.values() if flag in raw]
            elif name in ("rates", "coding"):
                row[name] = _station_rates(raw, coding_only=name == "coding")
            elif name == "modulation":
                row[name] = _station_modulation(raw, row)
            else:
                row[name] = _station_counters(raw, STATION_GROUPS[name])
            row["state"] = "reported"

    # Every family shares one pair of checks. A roam interrupts all of them.
    for row in by_id.values():
        if row.get("rates", {}).keys() & row.get("coding", {}).keys():
            raise ValueError("Conflicting station rates")
        families = [row, *(row[name] for name in STATION_GROUPS if name in row)]
        windows = {family["window_s"] for family in families if "window_s" in family}
        if len(windows) > 1 or (
            windows
            and any(
                family.get("interval_reason") in ("gap", "changed", "unknown_identity")
                for family in families
            )
        ):
            raise ValueError("Inconsistent station counter intervals")


def _station(raw):
    if not isinstance(raw, dict) or raw.keys() != {"state", "links"}:
        raise ValueError("Invalid station report")
    state, links = raw["state"], raw["links"]
    if (
        state not in ("checked", "unsupported", "no_interface", "unavailable")
        or not isinstance(links, list)
        or len(links) > MAX_INTERFACES
        or bool(links) != (state == "checked")
    ):
        raise ValueError("Invalid station status")
    rows = [_station_row(row) for row in links]
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate station alias")
    return {"state": state, "links": rows}


@dataclass(frozen=True, slots=True)
class _Report:
    reading: dict
    deadline: float
    station: dict | None
    epoch: int
    cache_since: float | None

    def expired(self, steady, epoch):
        return steady >= self.deadline or epoch != self.epoch

    def snapshot(self, steady, epoch):
        if self.expired(steady, epoch):
            return stale_wifi_reading(self.reading)
        if self.station is None:
            return self.reading
        station = (
            self.station
            if steady < self.deadline - (WIFI_TTL - LINK_STALE_S)
            else {"state": "stale", "links": []}
        )
        return {**self.reading, "station": station}


@dataclass(frozen=True, slots=True)
class _TrendSample:
    count: int | None
    omitted: int
    contributors: frozenset


class RemoteWifiFeed:
    """Keep only the latest aggregate snapshot for each Wi-Fi collector."""

    def __init__(self):
        self._retired = RetiredSources()
        self._nodes: dict[str, _Report] = {}
        self._channel_revision = 0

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
            survey = _survey(item.get("survey", []), backend=backend)
            interface = {
                "name": name,
                "state": status,
                "channels": channels,
                "survey": survey,
            }
            if "tx_levels" in item:
                if backend not in WIFI_BACKENDS:
                    raise ValueError("Missing transmit level backend")
                interface["tx_levels"] = _tx_levels(item["tx_levels"])
            if "operating_channels" in item:
                interface["operating_channels"] = _operating_channels(
                    item["operating_channels"], backend, interface.get("tx_levels")
                )
            if "reported_links" in item:
                interface["reported_links"] = _reported_links(
                    item["reported_links"], backend, interface
                )
            _channel_layouts(item, interface, backend)
            if "tx_queue" in item:
                queue = item["tx_queue"]
                if backend != "nl80211" or not valid_tx_queue(queue):
                    raise ValueError("Invalid Wi-Fi transmit queue")
                interface["tx_queue"] = dict(queue)
            if "radio_times_ms" in item:
                times = item["radio_times_ms"]
                if backend != "nl80211" or not valid_radio_times(times):
                    raise ValueError("Invalid whole-radio Wi-Fi interval")
                interface["radio_times_ms"] = dict(times)
            interface.update(_survey_groups(item, backend, channels, survey))
            if "survey_issue" in item:
                issue = item["survey_issue"]
                if (
                    survey
                    or ("radio_times_ms" in interface and issue != "no_reading")
                    or not isinstance(issue, str)
                    or issue not in SURVEY_ISSUES.get(backend, ())
                ):
                    raise ValueError("Invalid Wi-Fi survey status")
                interface["survey_issue"] = issue
            clean.append(interface)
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
        since = None
        if "cache_since" in data:
            if state != "fresh":
                raise ValueError("Cache start requires Wi-Fi results")
            since = _number(data["cache_since"], 0, at, "cache_since")
        total = _interface_total(data, "interface_total", clean)
        station = _station(data["station"]) if "station" in data else None
        if any("station_" + name in data for name in STATION_EXTENSIONS):
            _attach_station_extensions(station, data)
        if "station_interface_total" in data:
            if station is None:
                raise ValueError("Missing station report")
            station["interface_total"] = _interface_total(
                data, "station_interface_total", station["links"]
            )
        epoch = observation_clock.suspend_epoch()
        if old is None and len(self._nodes) >= MAX_SOURCES:
            oldest = min(
                (
                    key
                    for key, record in self._nodes.items()
                    if record.expired(steady, epoch)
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
        previous = None
        if old and not old.expired(steady, epoch) and old.cache_since == since:
            previous = old.reading
        self._channel_revision += 1
        reading = channel_revisions(
            _wifi_reading(state, clean, backend=backend, total=total),
            previous,
            self._channel_revision,
        )
        self._nodes[source] = _Report(
            {"id": source, "measured_at": at, **reading},
            steady + remaining,
            station,
            epoch,
            since,
        )

    def _contributing(self, steady, epoch):
        for record in self._nodes.values():
            if record.reading["count"] is None or record.expired(steady, epoch):
                continue
            yield record

    def trend_sample(self, steady, epoch) -> _TrendSample:
        """Bind coverage to the counted reports. Contributor identities stay private."""
        total = omitted = 0
        contributors = set()
        for record in self._contributing(steady, epoch):
            reading = record.reading
            total += reading["count"]
            omitted += cache_omissions(reading)
            contributors.add(
                (reading["id"], record.cache_since, cache_contributors(reading))
            )
        return _TrendSample(
            total if contributors else None, omitted, frozenset(contributors)
        )

    def count_update(
        self, steady: float, epoch: int
    ) -> tuple[int | None, float | None]:
        """Aggregate live channel counts and the first expiry that can change them."""
        total = 0
        deadline = None
        for record in self._contributing(steady, epoch):
            total += record.reading["count"]
            if deadline is None or record.deadline < deadline:
                deadline = record.deadline
        return (total if deadline is not None else None), deadline

    def summary(self, steady):
        epoch = observation_clock.suspend_epoch()
        return [
            record.snapshot(steady, epoch) for _, record in sorted(self._nodes.items())
        ]
