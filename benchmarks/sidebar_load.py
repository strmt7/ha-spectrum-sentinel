"""Bounded synthetic cache and projection costs. No HA or device access."""

import argparse
import json
import sys
import time
import zlib
from statistics import median, quantiles
from types import SimpleNamespace

from custom_components.spectrum_observatory.observations import (
    BLE_HISTORY_ROWS,
    MAX_BLE_RECORDS,
    BluetoothCache,
)


def distribution(samples):
    return {
        "p50_ms": round(median(samples), 4),
        "p95_ms": round(quantiles(samples, n=20)[18], 4),
    }


def bluetooth(repeated=False):
    """Match the evidence workload, excluding fixture construction and first pass."""
    cache = BluetoothCache(enabled=True)
    timing = []
    for i in range(BLE_HISTORY_ROWS + 1):
        steady = 1000 + i * 10
        seen = 1000 if repeated else steady - 0.1
        records = [
            SimpleNamespace(time=seen, rssi=-50 - j % 40)
            for j in range(MAX_BLE_RECORDS)
        ]
        start = time.perf_counter_ns()
        cache.record(records, scanners=1, at=1800000000 + steady, steady=steady)
        timing.append((time.perf_counter_ns() - start) / 1e6)
    rows = cache.signal_history(steady)
    assert len(rows) == BLE_HISTORY_ROWS == 120 and MAX_BLE_RECORDS == 2048
    if repeated:
        assert all(set(r) == {"at"} for r in rows)
    else:
        assert all(
            r["count"] == MAX_BLE_RECORDS
            and set(r) == {"at", "count", "median_dbm", "strongest_dbm"}
            for r in rows
        )
    assert not cache.signal_history(steady + 40)
    raw = encode(rows)
    if not repeated:
        assert len(raw) == 8401
    return {
        "rows": len(rows),
        "records": MAX_BLE_RECORDS,
        "first_ms": round(timing[0], 4),
        **distribution(timing[1:]),
        "bytes": len(raw),
        "zlib_bytes": len(zlib.compress(raw)),
    }


def bluetooth_expiry():
    """Exercise one distinct expiration per record within a single check."""
    cache = BluetoothCache(enabled=True)
    records = [
        SimpleNamespace(time=1000 - 60 + i / 64, rssi=-50 - i % 40)
        for i in range(MAX_BLE_RECORDS)
    ]
    builds = []
    queries = []
    for _ in range(BLE_HISTORY_ROWS + 1):
        cache.clear()
        start = time.perf_counter_ns()
        cache.record(iter(records), scanners=1, at=1800001000, steady=1000)
        builds.append((time.perf_counter_ns() - start) / 1e6)
        start = time.perf_counter_ns()
        counts = [
            cache.snapshot(1000 + i / 64)["count"] for i in range(MAX_BLE_RECORDS + 1)
        ]
        queries.append((time.perf_counter_ns() - start) / 1e6)
        assert counts == list(range(MAX_BLE_RECORDS, -1, -1))
        assert cache.snapshot(1032)["median_dbm"] is None
        assert cache.snapshot(1040)["state"] == "stale"
    return {
        "records": MAX_BLE_RECORDS,
        "snapshots_per_batch": MAX_BLE_RECORDS + 1,
        "samples": len(builds) - 1,
        "build": distribution(builds[1:]),
        "snapshot_batch": distribution(queries[1:]),
    }


def encode(data):
    return json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def projections(include_payload):
    from benchmarks.snapshot_fixtures import CASES, NOW, STEADY, fixture
    from custom_components.spectrum_observatory.snapshots import build_snapshot

    results = []
    for case in CASES:
        started = time.perf_counter_ns()
        runtime = fixture(case)
        setup_ms = (time.perf_counter_ns() - started) / 1e6
        for view in ("summary", "power", "survey"):
            timing = []
            for _ in range(41):
                start = time.perf_counter_ns()
                raw = encode(build_snapshot(runtime, NOW, STEADY, view=view))
                timing.append((time.perf_counter_ns() - start) / 1e6)
            data = json.loads(raw)
            assert ("power" in data) == (view == "power") and ("sweep" in data) == (
                view == "survey"
            )
            row = {
                "case": case,
                "view": view,
                "fixture_ms": round(setup_ms, 4),
                "first_ms": round(timing[0], 4),
                **distribution(timing[1:]),
                "bytes": len(raw),
                "zlib_bytes": len(zlib.compress(raw)),
                "history_rows": len(data["ble_signal_history"]),
                "waterfall_rows": len((data.get("power") or {}).get("waterfall", [])),
                "survey_bins": (data.get("sweep") or {}).get("bin_count", 0),
            }
            if include_payload:
                row["payload"] = data
            results.append(row)
    return results


def main():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=(
            "bluetooth",
            "repeated",
            "expiry",
            "projection",
            "fixtures",
            "reports",
        ),
        default="projection",
    )
    args = parser.parse_args()
    result = {"mode": args.mode}
    if args.mode in ("bluetooth", "repeated"):
        result["cache"] = bluetooth(args.mode == "repeated")
    elif args.mode == "expiry":
        result["cache"] = bluetooth_expiry()
    elif args.mode == "reports":
        from benchmarks.report_search import search_fixture

        result["payload"] = search_fixture()
    else:
        result["cases"] = projections(args.mode == "fixtures")
    if sys.platform.startswith("linux"):
        import resource

        result["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
