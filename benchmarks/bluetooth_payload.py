"""Matched Bluetooth diagnostic payload benchmark; no devices or network."""

import json
from dataclasses import dataclass
from gzip import compress
from importlib.metadata import version
from typing import ClassVar

from homeassistant.components.bluetooth.websocket_api import serialize_service_info

from custom_components.spectrum_observatory.observations import (
    BLE_AGE_S,
    BluetoothCache,
)
from custom_components.spectrum_observatory.receiver_paths import describe_paths

STEADY = 10_000.0
WALL = 1_800_000_000.0
CASE_SIZES = (32, 128, 512, 1024, 2048)
MIN_DENSE_REDUCTION = 100
PATH_BUDGET = 1600


@dataclass(frozen=True, slots=True)
class _Scanner:
    source: str
    current_mode: str = "passive"


@dataclass(frozen=True, slots=True)
class _Record:
    address: str
    source: str
    time: float
    rssi: int
    name: ClassVar[str] = "Beacon"
    manufacturer_data: ClassVar[dict[int, bytes]] = {65535: b"\x01\x02\x03\x04"}
    service_data: ClassVar[dict[str, bytes]] = {}
    service_uuids: ClassVar[tuple[str, ...]] = ()
    connectable: ClassVar[bool] = False
    tx_power: ClassVar[None] = None
    raw: ClassVar[None] = None


def _json(value):
    return json.dumps(
        value, separators=(",", ":"), sort_keys=True, allow_nan=False
    ).encode()


def _answer(rows, scanners):
    """Reconstruct the same registered-source decision from full device records."""
    newest = {s.source: None for s in scanners}
    counts = dict.fromkeys(newest, 0)
    measured = dict.fromkeys(newest, 0)
    for record in rows:
        age = WALL - record["time"]
        signal = record["rssi"]
        if 0 <= age <= BLE_AGE_S and (signal in (None, 127) or -127 <= signal <= 20):
            source = record["source"]
            if source in newest:
                counts[source] += 1
                if signal not in (None, 0, -127, 127):
                    measured[source] += 1
                if newest[source] is None or age < newest[source]:
                    newest[source] = age
    # Reconstruct ties from the decoded reference after fixing the newest age.
    signals = [
        max(
            (
                r["rssi"]
                for r in rows
                if r["source"] == source
                and WALL - r["time"] == age
                and r["rssi"] is not None
                and -127 < r["rssi"] <= 20
                and r["rssi"] != 0
            ),
            default=None,
        )
        for source, age in newest.items()
    ]
    return (
        list(newest.values()),
        signals,
        list(counts.values()),
        list(measured.values()),
    )


def measure(count):
    if count not in CASE_SIZES:
        raise ValueError("Use one of the fixed synthetic workload sizes")
    scanners = [_Scanner(f"02:00:00:00:01:{n:02x}") for n in range(4)]
    # One selected record per synthetic advertiser, spread across three
    # scanners. One registered scanner has no selected record at any size.
    records = [
        _Record(
            f"02:00:00:02:{n >> 8:02x}:{n & 255:02x}",
            scanners[n % 3].source,
            STEADY - (0.5 + n % 3 + 6 * (n // 3 % 25)),
            -50 - n % 40,
        )
        for n in range(count)
    ]
    # Actual Core record serializer, with the same compact JSON encoding on
    # both sides. No scanner list, stream framing or compression is counted.
    reference_wire = _json([serialize_service_info(r, WALL - STEADY) for r in records])
    cache = BluetoothCache(enabled=True)
    cache.record(
        records,
        scanners=len(scanners),
        at=WALL,
        steady=STEADY,
        scanner_inventory=scanners,
    )
    response = describe_paths(
        {
            "ble": cache.snapshot(STEADY),
            "wifi_hardware": None,
            "wifi_link": None,
            "power_sources": [],
            "receiver_health": {"receivers": []},
            "sweep_sources": [],
            "radio_sources": [],
            "feed_enabled": False,
        },
        local_wifi=None,
        wifi_relays=(),
        wifi_enabled=False,
        ble_scanners=cache.scanner_paths(STEADY),
    )
    candidate_wire = _json(response)
    candidates = [
        r for r in json.loads(candidate_wire)["rows"] if r["kind"] == "ble_scanner"
    ]
    decoded_records = json.loads(reference_wire)
    stale = sum(WALL - r["time"] > BLE_AGE_S for r in decoded_records)
    expected, signals, counts, measured = _answer(decoded_records, scanners)
    if (
        not 0 < stale < count
        or len(candidates) != len(scanners)
        or expected[:-1] != [0.5, 1.5, 2.5]
        or [r.get("selected_age_s") for r in candidates] != expected
        or sum(counts) != count - stale
        or [r.get("selected_count") for r in candidates] != counts
        or [r.get("selected_signal_count") for r in candidates] != measured
        or signals != [-50, -51, -52, None]
        or [r.get("selected_dbm") for r in candidates] != signals
        or [r["state"] for r in candidates] != ["reported"] * 3 + ["no_selected"]
    ):
        raise AssertionError(
            "The two payloads did not answer the same scanner question"
        )
    if any(r.address.encode() in candidate_wire for r in records) or any(
        scanner.source.encode() in candidate_wire for scanner in scanners
    ):
        raise AssertionError("The compact response included synthetic identifiers")
    return {
        "records": count,
        "stale_records": stale,
        "matching_scanner_answers": len(candidates),
        "full_records_bytes": len(reference_wire),
        "receiver_paths_bytes": len(candidate_wire),
        "full_over_compact": round(len(reference_wire) / len(candidate_wire), 2),
        "full_gzip_bytes": len(compress(reference_wire, mtime=0)),
        "receiver_paths_gzip_bytes": len(compress(candidate_wire, mtime=0)),
        # A purpose-built sender with the same out-of-band scanner order can
        # send just the answer vector; this is not a stock Core endpoint.
        "ages_only_bytes": len(_json(expected)),
        "ages_and_signals_bytes": len(_json([expected, signals])),
        "ages_signals_and_counts_bytes": len(_json([expected, signals, counts])),
        "with_signal_counts_bytes": len(_json([expected, signals, counts, measured])),
    }


def main():
    home_assistant = version("homeassistant")
    if home_assistant != "2026.12.2":
        raise RuntimeError("Run in the pinned Home Assistant Core 2026.12.2 test image")
    cases = [measure(count) for count in CASE_SIZES]
    if any(row["receiver_paths_bytes"] > PATH_BUDGET for row in cases):
        raise AssertionError("Receiver path JSON exceeded the synthetic payload budget")
    if any(
        row["full_records_bytes"] < MIN_DENSE_REDUCTION * row["receiver_paths_bytes"]
        for row in cases
        if row["records"] >= 1024
    ):
        raise AssertionError(
            "Dense-cache payload reduction fell below the benchmark target"
        )
    print(
        json.dumps(
            {"schema": 4, "core": home_assistant, "synthetic": True, "cases": cases},
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
