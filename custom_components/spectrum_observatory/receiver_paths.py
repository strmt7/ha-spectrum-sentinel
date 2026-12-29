"""Project existing observation paths; never discover, identify or control radios."""

from .mesh_observations import (
    ENTRY_STATES,
    MAX_BRIDGES,
    MAX_MATTER_CHANNELS,
    MAX_NODES,
    MAX_SERVER_ENDPOINTS,
    zwave_controller_info,
)
from .observations import (
    BLE_AGE_S,
    BLE_SCAN_MODES,
    CHANNEL_INTERVALS,
    MAX_BLE_RECORDS,
    valid_cached_tx,
    valid_connection_attempts,
    valid_slot_counts,
)

_DIRECT_STATES = frozenset(
    {
        "disabled",
        "missing",
        "loaded",
        "no_data",
        "no_interface",
        "no_iw",
        "no_scanner",
        "no_selected",
        "not_configured",
        "not_loaded",
        "not_setup",
        "partial",
        "reported",
        "stale",
        "unavailable",
        "unsupported",
        "waiting",
    }
)
_POWER_REPORTING = frozenset({"learning", "observing", "candidate", "elevated"})
_WAITING_REASONS = (
    "missing",
    "disabled",
    "restored",
    "incompatible",
    "unknown",
    "unavailable",
    "invalid",
)
_MESH_FIELDS = {
    "mesh": (),
    "zigbee": ("rssi_dbm", "lqi", "rssi_reports", "lqi_reports"),
    "zwave": (
        "tx",
        "rx",
        "dropped_tx",
        "dropped_rx",
        "nak",
        "can",
        "timeout_ack",
        "timeout_response",
        "timeout_callback",
        "background_dbm",
        "background_average_dbm",
        "background_status",
        "background_updated_ms",
    ),
    "matter": (),
    "matter_thread": (
        "channels",
        "cca_reports",
        "cca_errors",
        "busy_errors",
        "fcs_errors",
    ),
    "matter_wifi": (
        "rssi_dbm",
        "channels",
        "channels_truncated",
        "beacons_lost",
        "beacons_received",
    ),
    "matter_ethernet": ("wired_reports",),
    "thread_router": ("routers",),
}
_CONTROLLERS = {f"Controller {i}" for i in range(1, MAX_BRIDGES + 1)}
_MATTER_SERVERS = {f"Matter server {i}" for i in range(1, MAX_BRIDGES + 1)}


def _state(value):
    if value == "fresh":
        return "reported"
    return value if value in _DIRECT_STATES else "unknown"


def _path(kind, scope, state, *, source=None, at=None, basis=None, **detail):
    return {
        "kind": kind,
        "scope": scope,
        "source": source,
        "state": state,
        "at": at,
        "basis": basis if at is not None else None,
        **detail,
    }


def _wifi_paths(reading, scope, *, source=None):
    state = reading["state"]
    common = {
        "source": source,
        "at": reading["measured_at"],
        "basis": "check" if scope == "core" else "report",
        "method": reading.get("backend"),
    }
    # Cache access and operating-channel survey access are independent.
    current = state in {"fresh", "waiting", "unavailable"}
    has_survey = current and any(
        interface.get("noise_by_channel")
        or any("busy_ms" in row for row in interface.get("busy_by_channel", ()))
        or any(
            CHANNEL_INTERVALS.keys() & row.keys()
            for row in interface.get("airtime_by_channel", ())
        )
        or any(
            point["noise_dbm"] is not None
            or point.get("busy_pct") is not None
            or bool(point.get("airtime_ms"))
            or bool(point.get("channel_times_ms"))
            or bool(point.get("channel_scan_ms"))
            for point in interface.get("survey", ())
        )
        for interface in reading["interfaces"]
    )
    yield _path(
        "wifi_cache",
        scope,
        "no_recent" if state == "waiting" else _state(state),
        **common,
        **({"has_survey": has_survey} if current else {}),
        **(
            {"has_radio_times": True}
            if current and any(i.get("radio_times_ms") for i in reading["interfaces"])
            else {}
        ),
    )
    if has_survey:
        yield _path("wifi_survey", scope, "reported", **common)


def _driver_path(kind, report, enabled):
    if not enabled or report is None:
        return _path(kind, "core", "waiting" if enabled else "disabled")
    state = report["state"]
    if state == "checked":  # An interface can be visible without usable link data.
        states = {link["state"] for link in report["links"]}
        state = (
            "reported"
            if "reported" in states
            else "unavailable"
            if "unavailable" in states
            else "not_reported"
        )
    return _path(
        kind,
        "core",
        "no_data" if state == "not_reported" else _state(state),
        at=report["checked_at"],
        basis="check",
    )


def _wifi_interface_path(inventory, enabled):
    if (
        not enabled
        or inventory is None
        or (reading := inventory.get("interfaces")) is None
    ):
        return _path("wifi_interface", "core", "waiting" if enabled else "disabled")
    state = _state(reading["state"])
    counts = reading["counts"] if state in {"reported", "partial"} else None
    return _path(
        "wifi_interface",
        "core",
        state,
        at=inventory["checked_at"],
        basis="check",
        **(
            {"counts": {k: counts[k] for k in ("up", "down", "unknown")}}
            if counts
            else {}
        ),
    )


def _power_paths(sources, health, enabled):
    known = {row["id"] for row in sources}
    expected = health["receivers"]
    if not known and not expected:
        yield _path("rf_power", "relay", "waiting" if enabled else "disabled")
    for row in sources:
        reported = row["state"] in _POWER_REPORTING
        yield _path(
            "rf_power",
            "relay",
            "reported" if reported else _state(row["state"]),
            source=row["id"],
            at=row["measured_at"],
            basis="sample",
            **(
                {key: row[key] for key in ("start_hz", "end_hz", "unit")}
                if reported
                else {}
            ),
        )
    for row in expected:
        if row["id"] not in known:
            yield _path("rf_power", "relay", _state(row["state"]), source=row["id"])


def _valid_ble_signal(value):
    return type(value) in (int, float) and -127 < value <= 20 and value != 0


def _ble_scanner_path(row):
    state = _state(row["state"])
    detail = {"check_age_s": row["check_age_s"]}
    if state in ("reported", "no_selected", "partial"):
        if row["source"]:
            for key, allowed in (
                ("mode", BLE_SCAN_MODES),
                ("requested_mode", BLE_SCAN_MODES),
                ("scanner_type", ("usb", "uart", "remote")),
            ):
                value = row.get(key)
                if type(value) is str and value in allowed:
                    detail[key] = value
        if row["source"] and type(row.get("connectable")) is bool:
            detail["connectable"] = row["connectable"]
            total, free = row.get("connection_slots"), row.get("free_slots")
            if row["connectable"] and valid_slot_counts(total, free):
                detail.update(connection_slots=total, free_slots=free)
            attempts = row.get("connection_attempts")
            if row["connectable"] and valid_connection_attempts(attempts):
                detail["connection_attempts"] = attempts
        activity = row.get("scan_state")
        if (
            row["source"]
            and type(activity) is str
            and activity in ("scanning", "not_scanning", "connecting")
        ):
            detail["scan_state"] = activity
    count = row.get("selected_count")
    signals = row.get("selected_signal_count")
    if row["source"] and state == "no_selected" and type(count) is int and count == 0:
        detail["selected_count"] = 0
        if type(signals) is int and signals == 0:
            detail["selected_signal_count"] = 0
    if state == "reported" and "selected_age_s" in row:
        detail["selected_age_s"] = row["selected_age_s"]
        signal = row.get("selected_dbm")
        age = row["selected_age_s"]
        if row["source"] and type(age) in (int, float) and 0 <= age <= BLE_AGE_S:
            if type(count) is int and 1 <= count <= MAX_BLE_RECORDS:
                detail["selected_count"] = count
            if _valid_ble_signal(signal):
                detail["selected_dbm"] = signal
            if "selected_count" in detail and type(signals) is int:
                # The newest report is part of the same minute. If it has
                # no RSSI, at least one of the chosen reports lacks a reading.
                bounds = (1, count) if "selected_dbm" in detail else (0, count - 1)
                if bounds[0] <= signals <= bounds[1]:
                    detail["selected_signal_count"] = signals
            if "selected_dbm" not in row and detail.get("selected_signal_count"):
                earlier = row.get("earlier_signal_dbm")
                earlier_age = row.get("earlier_signal_age_s")
                if (
                    _valid_ble_signal(earlier)
                    and type(earlier_age) in (int, float)
                    and age < earlier_age <= BLE_AGE_S
                ):
                    detail["earlier_signal_dbm"] = earlier
                    detail["earlier_signal_age_s"] = earlier_age
            if valid_cached_tx(tx := row.get("cached_tx_dbm")):
                detail["cached_tx_dbm"] = tx
    return _path(
        "ble_scanner",
        "ha",
        state,
        source=row["source"],
        at=row["at"],
        basis="check",
        **detail,
    )


def _entry_states(pairs, expected):
    """Only publish a complete bounded breakdown of non-loaded entries."""
    if not isinstance(pairs, tuple) or not 1 <= len(pairs) <= MAX_BRIDGES:
        return ()
    counts = {}
    for pair in pairs:
        if not isinstance(pair, tuple) or len(pair) != 2:
            return ()
        key, count = pair
        if (
            type(key) is not str
            or key not in ENTRY_STATES
            or key in counts
            or type(count) is not int
            or not 1 <= count <= MAX_BRIDGES
        ):
            return ()
        counts[key] = count
    total = sum(counts.values())
    if total > MAX_BRIDGES or (expected is not None and total != expected):
        return ()
    return tuple(counts.items())


_MATTER_COUNTS = (
    ("channels", "channel_reports"),
    ("busy_errors", "busy_reports"),
    ("fcs_errors", "fcs_reports"),
    ("rssi_dbm", "rssi_reports"),
    ("beacons_lost", "beacons_lost_reports"),
    ("beacons_received", "beacons_received_reports"),
)
_ENTRY_LIMITS = ("registry", "enabled_entries")
_CACHE_LIMITS = {
    "zigbee": (*_ENTRY_LIMITS, "nodes", "gateways"),
    "matter": (*_ENTRY_LIMITS, "nodes", "endpoints", "first_server"),
    "zwave": (*_ENTRY_LIMITS, "devices"),
    "thread_router": _ENTRY_LIMITS,
}


def _channel_counts(values, reports, minimum):
    """Validate ordered role or version counts against their channel coverage."""
    if (
        type(values) is not tuple
        or not 1 <= len(values) <= 7 - minimum
        or reports is None
    ):
        return ()
    previous = minimum - 1
    for pair in values:
        if type(pair) is not tuple or len(pair) != 2:
            return ()
        code, count = pair
        if type(code) is not int or not previous < code <= 6:
            return ()
        if type(count) is not int or not 1 <= count <= reports:
            return ()
        previous = code
    return values


def _channel_nodes(values, channels, reports, truncated):
    """Each endpoint contributes at most one channel per transport."""
    if (
        type(values) is not tuple
        or not 2 <= len(values) == len(channels)
        or reports is None
        or (truncated and len(channels) != MAX_MATTER_CHANNELS)
    ):
        return ()
    previous = total = 0
    for ch, pair in zip(channels, values, strict=True):
        if type(pair) is not tuple or len(pair) != 2:
            return ()
        code, count = pair
        if type(code) is not int or code != ch or ch <= previous:
            return ()
        if type(count) is not int or not 1 <= count <= reports:
            return ()
        previous = ch
        total += count
    if truncated:
        return values if total < MAX_SERVER_ENDPOINTS else ()
    return values if reports <= total <= MAX_SERVER_ENDPOINTS else ()


def _channel_signals(values, channels, detail):
    """A sparse, ordered subset of the displayed Wi-Fi channel counts."""
    if type(values) is not tuple or len(values) > len(channels):
        return None
    rssi = detail.get("rssi_dbm")
    reports = detail.get("rssi_reports")
    total = detail.get("channel_reports")
    if (
        not reports
        or not total
        or type(rssi) is not tuple
        or len(rssi) != 2
        or not all(type(v) is int for v in rssi)
        or not -120 <= rssi[0] <= rssi[1] <= 0
    ):
        return None
    counts = dict(detail.get("channel_nodes", ()))
    if len(channels) == 1 and not detail.get("channels_truncated"):
        counts[channels[0]] = total
    if len(counts) != len(channels):
        return None
    previous = paired = 0
    for group in values:
        if (
            type(group) is not tuple
            or len(group) != 4
            or not all(type(v) is int for v in group)
        ):
            return None
        ch, count, low, high = group
        if (
            ch <= previous
            or not 1 <= count <= min(counts.get(ch, 0), reports)
            or not rssi[0] <= low <= high <= rssi[1]
        ):
            return None
        previous = ch
        paired += count
    # Only nodes contributing to several bars can be counted more than once.
    if (
        not detail.get("channels_truncated")
        and paired > reports + sum(counts.values()) - total
    ):
        return None
    return values


def _zigbee_roles(row, detail):
    """Count the union of the two sets of devices, without identifiers."""
    roles = row.get("device_roles")
    if type(roles) is not dict or len(roles) != 3:
        return None
    counts = {key: roles.get(key) for key in ("routers", "end_devices", "unknown")}
    if not all(type(n) is int and 0 <= n <= MAX_NODES for n in counts.values()):
        return None
    if not counts["routers"] and not counts["end_devices"]:
        return None
    fields = [
        detail.get(key)
        for metric, key in (("lqi", "lqi_reports"), ("rssi_dbm", "rssi_reports"))
        if detail.get(metric)
    ]
    if not fields or not all(type(n) is int and 1 <= n <= MAX_NODES for n in fields):
        return None
    if max(fields) <= sum(counts.values()) <= min(sum(fields), MAX_NODES):
        return counts
    return None


def _mesh_path(row):
    family, state = row["family"], _state(row["state"])
    aliases = (
        _CONTROLLERS
        if family == "zwave"
        else _MATTER_SERVERS
        if family.startswith("matter")
        else ()
    )
    source = row.get("source")
    if type(source) is not str or source not in aliases:
        source = None
    detail = (
        {key: row[key] for key in _MESH_FIELDS.get(family, ()) if key in row}
        if state in {"reported", "loaded"}
        else {}
    )
    if family == "zwave" and source and state in {"reported", "no_data"}:
        info = row.get("controller_info")
        if type(info) is dict and (filtered := zwave_controller_info(info)):
            detail["controller_info"] = filtered
    if family == "zigbee" and state == "reported":
        if roles := _zigbee_roles(row, detail):
            detail["device_roles"] = roles
    if family == "zigbee" and state in {"reported", "no_data"}:
        for key in ("network_channel", "tx_power_dbm"):
            if key in row:
                detail[key] = row[key]
    if state == "unavailable" and family in {"matter", "zwave"} and source is not None:
        if row.get("server_connected") is False:
            detail["server_connected"] = False
        elif family == "zwave" and row.get("driver_not_ready") is True:
            detail["driver_not_ready"] = True
        elif family == "matter" and row.get("node_list_unavailable") is True:
            detail["node_list_unavailable"] = True
        revision = row.get("outage_revision")
        if (
            type(revision) is str
            and len(revision) == 16
            and all(c in "0123456789abcdef" for c in revision)
        ):
            detail["outage_revision"] = revision
    if state == "reported" and family in {"matter_thread", "matter_wifi"}:
        for metric, counter in _MATTER_COUNTS:
            count = row.get(counter)
            if detail.get(metric) and type(count) is int and 1 <= count <= MAX_NODES:
                detail[counter] = count
        key, minimum = (
            ("wifi_versions", 0) if family == "matter_wifi" else ("thread_roles", 1)
        )
        channels = detail.get("channels")
        low, high = (1, 65534) if family == "matter_wifi" else (11, 26)
        if (
            type(channels) is tuple
            and 1 <= len(channels) <= MAX_MATTER_CHANNELS
            and all(type(ch) is int and low <= ch <= high for ch in channels)
        ):
            distribution = _channel_nodes(
                row.get("channel_nodes"),
                channels,
                detail.get("channel_reports"),
                detail.get("channels_truncated") is True,
            )
            if distribution:
                detail["channel_nodes"] = distribution
            if family == "matter_wifi":
                signals = _channel_signals(
                    row.get("channel_rssi_dbm"), channels, detail
                )
                if signals is not None:
                    detail["channel_rssi_dbm"] = signals
            counts = _channel_counts(
                row.get(key), detail.get("channel_reports"), minimum
            )
            if counts:
                detail[key] = counts
    limit = row.get("cache_limit")
    if (
        state == "partial"
        and type(limit) is str
        and limit in _CACHE_LIMITS.get(family, ())
    ):
        detail["cache_limit"] = limit
    loaded, eligible = row.get("loaded"), row.get("eligible")
    if (
        row.get("coverage") == "partial"
        and type(loaded) is int
        and type(eligible) is int
        and 0 < loaded < eligible <= MAX_BRIDGES
        and state in {"loaded", "reported", "no_data", "unavailable", "partial"}
    ):
        detail.update(coverage="partial", loaded=loaded, eligible=eligible)
    if (
        family in _MESH_FIELDS
        and family != "mesh"
        and (state == "not_loaded" or "coverage" in detail)
    ):
        expected = eligible - loaded if "coverage" in detail else None
        if states := _entry_states(row.get("entry_states"), expected):
            detail["entry_states"] = states
    if "check_age_s" in row:
        detail["check_age_s"] = row["check_age_s"]
    return _path(
        "mesh_cache",
        "ha_mesh",
        state,
        family=family if family in _MESH_FIELDS else "mesh",
        source=source,
        at=row.get("at"),
        basis="cache_check",
        **detail,
    )


def describe_paths(
    snapshot,
    *,
    local_wifi,
    wifi_relays,
    wifi_enabled,
    ha_signals=(),
    ble_scanners=(),
    mesh=(),
):
    """Versioned admin view of bounded, already-admitted source summaries."""
    ble = snapshot["ble"]
    rows = [
        _driver_path("wifi_inventory", snapshot["wifi_hardware"], wifi_enabled),
        _wifi_interface_path(snapshot["wifi_hardware"], wifi_enabled),
        *(
            _wifi_paths(local_wifi, "core")
            if wifi_enabled and local_wifi is not None
            else [
                _path("wifi_cache", "core", "waiting" if wifi_enabled else "disabled")
            ]
        ),
        _driver_path("wifi_link", snapshot["wifi_link"], wifi_enabled),
        _path(
            "ble_cache",
            "ha",
            "no_recent" if ble["state"] == "waiting" else _state(ble["state"]),
            at=ble.get("measured_at"),
            basis="check",
        ),
        *(_ble_scanner_path(row) for row in ble_scanners),
        *(_mesh_path(row) for row in mesh),
    ]
    for reading in wifi_relays:
        rows.extend(_wifi_paths(reading, "relay", source=reading["id"]))
    rows.extend(
        _power_paths(
            snapshot["power_sources"],
            snapshot["receiver_health"],
            snapshot["feed_enabled"],
        )
    )
    for row in snapshot["sweep_sources"]:
        rows.append(
            _path(
                "rf_survey",
                "relay",
                _state(row["state"]),
                source=row["id"],
                at=row["measured_at"],
                basis="survey_end",
                method=row["backend"],
                **(
                    {"covered_hz": row["covered_hz"]} if row["state"] == "fresh" else {}
                ),
            )
        )
    rows.extend(
        _path(
            "radio_metrics",
            "relay",
            _state(row["state"]),
            source=row["id"],
            at=row["measured_at"],
            basis="sample",
            medium=row["medium"],
        )
        for row in snapshot["radio_sources"]
    )
    for row in ha_signals:
        # Older panels ignore unknown kinds. They must never display a ratio
        # as dBm, including in the help for a stale or invalid reading.
        relative = row.get("unit") == "dB"
        field = "signal_db" if relative else "signal_dbm"
        path = _path(
            "ha_signal_db" if relative else "ha_signal",
            "ha_entity",
            _state(row["state"]),
            source=row.get("source"),
            at=row.get("reported_at"),
            basis="ha_report",
        )
        if row.get("selected") is True:
            path["selected"] = True
            if (
                row["state"] == "waiting"
                and path["at"] is None
                and row.get("waiting_reason") in _WAITING_REASONS
            ):
                path["waiting_reason"] = row["waiting_reason"]
        elif (
            row.get("disabled_signal") is True
            and row["state"] == "waiting"
            and path["source"] is None
            and path["at"] is None
            and not relative
        ):
            path["disabled_signal"] = True
        if row["state"] == "reported":
            path[field] = row[field]
            if row.get("resumed_after_gap") is True:
                path["resumed_after_gap"] = True
            elif previous := row.get("previous_report"):
                if field in previous:
                    path["previous_report"] = {
                        "at": previous["at"],
                        field: previous[field],
                    }
        elif row["state"] == "unavailable" and row.get("reading_issue") in (
            "unknown",
            "unavailable",
            "invalid",
        ):
            path["reading_issue"] = row["reading_issue"]
        rows.append(path)
    return {"version": 1, "rows": rows}
