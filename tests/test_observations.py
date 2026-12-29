"""Fixture tests of read-only Wi-Fi and BLE observation adapters."""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.spectrum_observatory import nl80211, observations, remote_wifi
from custom_components.spectrum_observatory.observations import (
    BluetoothCache,
    bluetooth_summary,
    parse_wifi_cache,
    read_wifi_cache,
    wifi_channel,
)
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed

CACHE = """BSS 00:11:22:aa:bb:cc(on wireless0) -- associated
    freq: 2412
    signal: -54.00 dBm
    last seen: 210 ms ago
    SSID: Private network
BSS 00:11:22:aa:bb:cd(on wireless0)
    freq: 2412
    signal: -62.00 dBm
    last seen: 330 ms ago
    SSID: Other private network
BSS 00:11:22:aa:bb:ce(on wireless0)
    freq: 5955
    signal: -60.00 dBm
    last seen: 180001 ms ago
BSS 00:11:22:aa:bb:cf(on wireless0)
    freq: 2462
    signal: -60.00 dBm
BSS 00:11:22:aa:bb:dd(on wireless0)
    freq: 5520
    signal: -3.00 dBm
    last seen: -1 ms ago
"""


class ObservationsTests(unittest.TestCase):
    def test_channel_revision_tracks_individual_interfaces_without_driver_ids(self):
        def read(names, backend="iw"):
            return {
                "backend": backend,
                "interfaces": [
                    {"name": name, "channels": parse_wifi_cache(CACHE)}
                    for name in names
                ],
            }

        def versions(reading):
            return [row["channel_revision"] for row in reading["interfaces"]]

        ids = {"a": (1, 12345678), "b": (2, 23456789)}
        updated = {**ids, "b": (2, 34567890)}
        raw = read("ab")
        project = observations.channel_revisions
        first = project(raw, None, 1, ids=ids)
        self.assertNotIn("channel_revision", json.dumps(raw))
        second = project(read("ba"), first, 2, ids=updated, previous_ids=ids)
        self.assertEqual(versions(second), [2, 1])
        self.assertEqual(versions(first), [1, 1])
        self.assertNotIn("34567890", json.dumps(second))
        third = project(read("a"), second, 3, ids={}, previous_ids=updated)
        self.assertEqual(versions(third), [3])
        fourth = project(read("ab"), third, 4, ids={}, previous_ids={})
        self.assertEqual(versions(fourth), [3, 4])
        self.assertEqual(versions(project(read("ab", "nl80211"), fourth, 5)), [5, 5])
        self.assertEqual(versions(project(read("ab"), read(""), 6)), [6, 6])

    def test_collects_fresh_access_point_counts_without_identifiers(self):
        rows = parse_wifi_cache(CACHE)
        self.assertEqual(
            rows,
            [
                {
                    "band": "2.4 GHz",
                    "frequency_mhz": 2412,
                    "channel": 1,
                    "count": 2,
                    "median_dbm": -58.0,
                    "strongest_dbm": -54.0,
                }
            ],
        )
        self.assertNotIn("Private", repr(rows))
        self.assertNotIn("00:11", repr(rows))

    def test_iw_signed_hundredths_and_offset_format(self):
        def cached(freq, signal):
            return f"BSS private\n freq: {freq}\n signal: {signal} dBm\n last seen: 1 ms ago\n"

        for raw, expected in (
            ("-53.-05", -53.05),
            ("-53.-70", -53.7),
            ("0.-01", -0.01),
            ("-53.05", -53.05),
        ):
            with self.subTest(raw=raw):
                [row] = parse_wifi_cache(cached("2412.0", raw))
                self.assertEqual(row["strongest_dbm"], expected)
                self.assertEqual(row["channel"], 1)
        for raw in ("-53.-00", "-53.-1", "12.-05", "-127.-01"):
            self.assertEqual(parse_wifi_cache(cached("2412", raw)), [])
        self.assertEqual(parse_wifi_cache(cached("2412.5 MHz", "-53.00")), [])
        self.assertEqual(
            parse_wifi_cache(cached("2412 MHz", "-53.00"))[0]["channel"], 1
        )

    def test_iw_relative_age_is_unique_and_distinct_from_boot_time(self):
        record = "BSS fixture\nfreq: 915.5\nsignal: 0/100\nlast seen: 1 ms ago\n"
        [reading] = parse_wifi_cache(record + "last seen: 1.500s [boottime]\n")
        self.assertEqual(reading["frequency_mhz"], 915.005)
        self.assertEqual(reading["relative_signal"]["strongest"], 0)
        for duplicate in ("1", "120001"):
            self.assertEqual(
                parse_wifi_cache(record + f"last seen: {duplicate} ms ago\n"), []
            )

    def test_iw_centers_and_signed_signal_cover_the_full_field_ranges(self):
        def read(center, signal):
            text = f"BSS synthetic\n freq: {center}\n signal: {signal} dBm\n last seen: 1 ms ago"
            [(freq, strength, _)] = observations._iw_records(text)
            return freq, strength

        for base in (100, 915, 2412, 58320, 99999):
            centers = set()
            for offset in range(1000):
                freq, _ = read(f"{base}.{offset}", "-64.-09")
                self.assertEqual(freq, nl80211.center_mhz(base, offset))
                encoded = json.dumps({"frequency_mhz": freq})
                self.assertEqual(remote_wifi._frequency(json.loads(encoded)), freq)
                centers.add(freq)
            self.assertEqual(len(centers), 1000)

        for raw in range(-12700, 1):
            # C integer division truncates toward zero. The remainder keeps its sign.
            whole = -(abs(raw) // 100)
            remainder = raw - whole * 100
            sign = "-" if remainder < 0 else ""
            _, strength = read("2412.0", f"{whole}.{sign}{abs(remainder):02}")
            self.assertEqual(strength, raw / 100)

    def test_common_wifi_channel_grids_and_special_cases(self):
        expected = {
            2484: ("2.4 GHz", 14),
            5500: ("5 GHz", 100),
            5955: ("6 GHz", 1),
            5935: ("6 GHz", 2),
            58320: ("60 GHz", 1),
            2453: ("Other", None),
        }
        for frequency, result in expected.items():
            self.assertEqual(wifi_channel(frequency), result)

    def test_bluetooth_le_rssi_octets_distinguish_discovery_from_signal(self):
        for raw in range(256):
            dbm = int.from_bytes(bytes([raw]), signed=True)
            reading = bluetooth_summary(
                [SimpleNamespace(time=99, rssi=dbm)], scanners=1, now=100
            )
            with self.subTest(raw=raw, dbm=dbm):
                discovered = -127 <= dbm <= 20 or raw == 0x7F
                measured = -126 <= dbm <= 20 and dbm != 0
                self.assertEqual(reading["count"], int(discovered))
                self.assertEqual(reading["signal_count"], int(measured))
                self.assertEqual(reading["state"], "fresh" if discovered else "waiting")
                for key in ("median_dbm", "strongest_dbm"):
                    self.assertEqual(reading[key], dbm if measured else None)

    def test_bluetooth_activity_pairs_signal_coverage_at_each_expiry(self):
        cache = BluetoothCache(enabled=True)
        private = dict(source="private-adapter", address="private-address", tx_power=4)
        records = [
            SimpleNamespace(time=40, rssi=-61, **private),
            SimpleNamespace(time=43, rssi=127, **private),
            SimpleNamespace(time=43, rssi=-74, **private),
            SimpleNamespace(time=49, **private),
            SimpleNamespace(time=101, rssi=-57, **private),
        ]
        cache.record(records, scanners=2, at=900, steady=100)
        retained = cache.activity_counts(100)
        self.assertEqual(retained, {"ble": 4, "ble_signals": 2})
        for steady, addresses, signals in (
            (100.01, 3, 1),
            (103, 3, 1),
            (103.01, 1, 0),
            (109, 1, 0),
            (109.01, 0, 0),
        ):
            with (
                self.subTest(steady=steady),
                patch.object(cache, "snapshot", wraps=cache.snapshot) as snapshot,
            ):
                self.assertEqual(
                    cache.activity_counts(steady),
                    {"ble": addresses, "ble_signals": signals},
                )
                snapshot.assert_called_once_with(steady)
        self.assertEqual(cache.activity_counts(140), {"ble": None})
        cache.record(records[:4], scanners=2, at=910, steady=110)
        self.assertEqual(cache.activity_counts(110), {"ble": 0, "ble_signals": 0})
        self.assertEqual(retained, {"ble": 4, "ble_signals": 2})

    def test_bluetooth_activity_uses_window_counts_even_without_new_packets(self):
        cache = BluetoothCache(enabled=True)
        missing = [
            SimpleNamespace(time=100, rssi=rssi) for rssi in (127, 0, None, -127)
        ]
        measured = [SimpleNamespace(time=100, rssi=-61)]
        for steady in (100, 110):
            cache.record(missing + measured, scanners=1, at=steady + 800, steady=steady)
            self.assertEqual(
                cache.activity_counts(steady), {"ble": 5, "ble_signals": 1}
            )
        self.assertEqual(cache.signal_history(110), [{"at": 910}])
        cache.record(
            measured * observations.MAX_BLE_RECORDS, scanners=1, at=920, steady=120
        )
        self.assertEqual(cache.activity_counts(120), {"ble": 2048, "ble_signals": 2048})
        cache.record(
            measured * (observations.MAX_BLE_RECORDS + 1),
            scanners=1,
            at=930,
            steady=130,
        )
        self.assertEqual(cache.activity_counts(130), {"ble": None})
        cache.unavailable(at=940, steady=140)
        self.assertEqual(cache.activity_counts(140), {"ble": None})
        cache.record([], scanners=0, at=950, steady=150)
        self.assertEqual(cache.activity_counts(150), {"ble": None})
        cache.clear()
        self.assertEqual(cache.activity_counts(150), {"ble": None})
        self.assertEqual(
            BluetoothCache(enabled=False).activity_counts(150), {"ble": None}
        )

    def test_bluetooth_rejects_stale_entries_and_invalid_rssi(self):
        infos = [
            SimpleNamespace(time=99, rssi=-40, address="private-1"),
            SimpleNamespace(time=87, rssi=-60, address="private-2"),
            SimpleNamespace(time=1, rssi=-8, address="private-3"),
            SimpleNamespace(time=95, rssi=126, address="private-4"),
        ]
        self.assertEqual(
            bluetooth_summary(infos, scanners=2, now=100),
            {
                "state": "fresh",
                "count": 2,
                "scanners": 2,
                "signal_count": 2,
                "median_dbm": -50.0,
                "strongest_dbm": -40,
            },
        )
        self.assertEqual(bluetooth_summary([], scanners=2, now=100)["state"], "waiting")
        self.assertEqual(
            bluetooth_summary(infos, scanners=0, now=100)["state"], "no_scanner"
        )


class BluetoothCheckTests(unittest.TestCase):
    def test_advertiser_tx_metadata_is_optional_and_independent_of_rssi(self):
        cache = BluetoothCache(enabled=True)
        scanner = SimpleNamespace(source="private")
        for i, value in enumerate(
            [*range(-128, 128), 128, True, False, None, "8", 3.5]
        ):
            now = 100 + i
            record = SimpleNamespace(
                source=scanner.source, time=now, rssi=0, tx_power=value
            )
            cache.record(
                [record], scanners=1, at=now, steady=now, scanner_inventory=[scanner]
            )
            [row] = cache.scanner_paths(now)
            with self.subTest(value=value):
                if type(value) is int and -126 <= value <= 126:
                    self.assertEqual(row["cached_tx_dbm"], value)
                else:
                    self.assertNotIn("cached_tx_dbm", row)
                self.assertNotIn("selected_dbm", row)
                self.assertNotIn("cached_tx_dbm", cache.snapshot(now))
                self.assertNotIn("private", repr(row))

    def test_advertiser_tx_requires_one_newest_record_and_complete_attribution(self):
        scanner = SimpleNamespace(source="first")
        older = SimpleNamespace(source="first", time=95, rssi=-51, tx_power=8)
        newest = SimpleNamespace(source="first", time=99, rssi=-65, tx_power=-6)
        tied = SimpleNamespace(source="first", time=99, rssi=-60, tx_power=2)

        def observe(records, scanners=1):
            cache = BluetoothCache(enabled=True)
            cache.record(
                records,
                scanners=scanners,
                at=100,
                steady=100,
                scanner_inventory=[scanner],
            )
            return cache.scanner_paths(100)[0]

        for records in ([older, newest], [newest, older], [older, older, newest]):
            self.assertEqual(observe(records)["cached_tx_dbm"], -6)
        for records in ([newest, tied], [tied, newest, older]):
            row = observe(records)
            self.assertNotIn("cached_tx_dbm", row)
            self.assertEqual(row["selected_dbm"], -60)
        self.assertNotIn("cached_tx_dbm", observe([newest], 2))
        self.assertNotIn(
            "cached_tx_dbm", observe([newest, SimpleNamespace(time=97, rssi=-59)])
        )
        overflow = [newest] + [older] * observations.MAX_BLE_RECORDS
        self.assertNotIn("cached_tx_dbm", observe(overflow))

        class MissingPower:
            source, time, rssi = "first", 100, -58

            @property
            def tx_power(self):
                raise RuntimeError("unavailable")

        row = observe([older, MissingPower()])
        self.assertNotIn("cached_tx_dbm", row)
        self.assertEqual(row["selected_dbm"], -58)

    def test_scanner_signal_coverage_survives_a_newer_unmeasured_report(self):
        roster = [SimpleNamespace(source=f"private-{i}") for i in range(3)]
        records = [
            SimpleNamespace(source=roster[index].source, time=stamp, rssi=signal)
            for index, stamp, signal in (
                (0, 40, -85),
                (0, 70, 127),
                (0, 70, -47),
                (0, 99, None),
                (1, 41, -127),
                (1, 88, 0),
                (1, 88, -60),
            )
        ]
        cache = BluetoothCache(enabled=True)
        cache.record(
            iter(records), scanners=3, at=1000, steady=100, scanner_inventory=roster
        )
        for now, expected in (
            (100, [(4, 2), (3, 1), (0, 0)]),
            (100.01, [(3, 1), (3, 1), (0, 0)]),
            (101.01, [(3, 1), (2, 1), (0, 0)]),
            (130, [(3, 1), (2, 1), (0, 0)]),
            (130.01, [(1, 0), (2, 1), (0, 0)]),
        ):
            with self.subTest(now=now):
                rows = cache.scanner_paths(now)
                self.assertEqual(
                    [
                        (r["selected_count"], r.get("selected_signal_count"))
                        for r in rows
                    ],
                    expected,
                )
                self.assertEqual(
                    cache.snapshot(now)["signal_count"], sum(n for _, n in expected)
                )
                self.assertNotIn("selected_dbm", rows[0])
                self.assertEqual(rows[1]["selected_dbm"], -60)
                if now <= 130:
                    self.assertEqual(rows[0].get("earlier_signal_dbm"), -47)
                    self.assertEqual(rows[0]["earlier_signal_age_s"], now - 70)
                else:
                    self.assertNotIn("earlier_signal_dbm", rows[0])
                    self.assertNotIn("earlier_signal_age_s", rows[0])
                self.assertNotIn("earlier_signal_dbm", rows[1])
                self.assertNotIn("private-", repr(rows))
        self.assertTrue(
            all("selected_signal_count" not in row for row in cache.scanner_paths(140))
        )

    def test_earlier_signal_uses_latest_measured_time_and_never_replaces_selected(self):
        roster = [SimpleNamespace(source="private-proxy")]
        records = [
            SimpleNamespace(source=roster[0].source, time=t, rssi=rssi, tx_power=tx)
            for t, rssi, tx in (
                (98, 127, 0),
                (97, 0, 7),
                (95, -64, 2),
                (95, -72, 4),
                (90, -35, 8),
            )
        ]
        for sequence in (records, reversed(records)):
            cache = BluetoothCache(enabled=True)
            cache.record(
                sequence, scanners=1, at=1000, steady=100, scanner_inventory=roster
            )
            [row] = cache.scanner_paths(105)
            self.assertEqual(row.get("earlier_signal_dbm"), -64)
            self.assertEqual(row["earlier_signal_age_s"], 10)
            self.assertEqual(row["selected_age_s"], 7)
            self.assertEqual(row["cached_tx_dbm"], 0)
            self.assertNotIn("selected_dbm", row)
            self.assertNotIn("private", json.dumps(row))
            for now in (99, 140):
                [stale] = cache.scanner_paths(now)
                self.assertNotIn("earlier_signal_dbm", stale)
                self.assertNotIn("earlier_signal_age_s", stale)
            cache.record(
                records[:2], scanners=1, at=1006, steady=106, scanner_inventory=roster
            )
            [current] = cache.scanner_paths(106)
            self.assertNotIn("earlier_signal_dbm", current)
            self.assertNotIn("earlier_signal_age_s", current)

    def test_earlier_signal_needs_a_complete_attributable_minute(self):
        scanner = SimpleNamespace(source="private-proxy")
        older = SimpleNamespace(source=scanner.source, time=90, rssi=-55)
        latest = SimpleNamespace(source=scanner.source, time=99, rssi=None)
        for scanners, extra in (
            (2, []),
            (1, [SimpleNamespace(time=80, rssi=-41)]),
            (1, [older] * observations.MAX_BLE_RECORDS),
        ):
            cache = BluetoothCache(enabled=True)
            cache.record(
                [older, latest, *extra],
                scanners=scanners,
                at=1000,
                steady=100,
                scanner_inventory=[scanner],
            )
            row = cache.scanner_paths(100)[0]
            self.assertNotIn("earlier_signal_dbm", row)
            self.assertNotIn("earlier_signal_age_s", row)
            self.assertNotIn("selected_dbm", row)

    def test_scanner_signal_counts_match_direct_filter_at_record_limit(self):
        roster = [SimpleNamespace(source=f"private-{i}") for i in range(16)]
        records = [
            SimpleNamespace(
                source=roster[i % 16].source,
                time=40 + (i * 13 % 241) / 4,
                rssi=(None, -127, -81, 127, 0, -55, -65)[i % 7],
            )
            for i in range(observations.MAX_BLE_RECORDS)
        ]
        cache = BluetoothCache(enabled=True)
        cache.record(
            iter(records),
            scanners=len(roster),
            at=1000,
            steady=100,
            scanner_inventory=roster,
        )
        for step in range(320):
            now = 100 + step / 8
            expected = {item.source: [0, 0] for item in roster}
            newest = {}
            measured = {}
            for record in records:
                if now - record.time <= 60:
                    pair = expected[record.source]
                    pair[0] += 1
                    pair[1] += record.rssi in (-81, -55, -65)
                    newest[record.source] = max(
                        newest.get(record.source, 0), record.time
                    )
                    if record.rssi in (-81, -55, -65):
                        measured[record.source] = max(
                            measured.get(record.source, (0, 0)),
                            (record.time, record.rssi),
                        )
            rows = cache.scanner_paths(now)
            self.assertEqual(
                [
                    [row["selected_count"], row.get("selected_signal_count")]
                    for row in rows
                ],
                list(expected.values()),
                now,
            )
            for row, scanner in zip(rows, roster, strict=True):
                stamp, value = measured.get(scanner.source, (None, None))
                earlier = stamp is not None and stamp < newest[scanner.source]
                self.assertEqual(row.get("selected_dbm"), None if earlier else value)
                self.assertEqual(
                    row.get("earlier_signal_dbm"), value if earlier else None
                )
                self.assertEqual(
                    row.get("earlier_signal_age_s"), now - stamp if earlier else None
                )

    def test_scanner_counts_expire_between_checks_including_tied_records(self):
        cache = BluetoothCache(enabled=True)
        a, b = roster = [SimpleNamespace(source=f"private-{i}") for i in range(2)]
        records = [
            SimpleNamespace(source=radio.source, time=stamp, rssi=signal)
            for radio, stamp, signal in (
                (a, 80, -52),
                (a, 42, -55),
                (b, 70, 0),
                (a, 42, -127),
                (b, 40, None),
                (a, 39, -25),
                (a, 41, -80),
                (a, 101, -32),
            )
        ]
        cache.record(
            iter(records), scanners=2, at=1000, steady=100, scanner_inventory=roster
        )
        for now, expected in (
            (100, [4, 2]),
            (100.01, [4, 1]),
            (101, [4, 1]),
            (101.01, [3, 1]),
            (102, [3, 1]),
            (102.01, [1, 1]),
            (130, [1, 1]),
            (130.01, [1, 0]),
            (139.99, [1, 0]),
        ):
            with self.subTest(now=now):
                rows = cache.scanner_paths(now)
                self.assertEqual([row["selected_count"] for row in rows], expected)
                self.assertEqual(cache.snapshot(now)["count"], sum(expected))
                self.assertNotIn("private-", repr(rows))
        self.assertTrue(
            all("selected_count" not in row for row in cache.scanner_paths(140))
        )

    def test_scanner_counts_need_a_complete_check_and_identifiable_records(self):
        scanner = SimpleNamespace(source="private-proxy")
        record = SimpleNamespace(source=scanner.source, time=98, rssi=-54)
        for records, scanners in (
            ([record] * observations.MAX_BLE_RECORDS, 1),
            ([record] * (observations.MAX_BLE_RECORDS + 1), 1),
            ([record, SimpleNamespace(time=99, rssi=-66)], 1),
            ([record], 2),
            ([], 1),
        ):
            cache = BluetoothCache(enabled=True)
            cache.record(
                records,
                scanners=scanners,
                at=1000,
                steady=100,
                scanner_inventory=[scanner],
            )
            row = cache.scanner_paths(100)[0]
            if len(records) in (0, observations.MAX_BLE_RECORDS):
                self.assertEqual(row["selected_count"], len(records))
                self.assertEqual(row["selected_signal_count"], len(records))
            else:
                self.assertNotIn("selected_count", row)
                self.assertNotIn("selected_signal_count", row)
                self.assertEqual(row["state"], "reported")

    def test_scanner_paths_use_only_selected_cache_times_and_safe_metadata(self):
        cache = BluetoothCache(enabled=True)
        wall = 1_800_000_000
        a = SimpleNamespace(
            source="fixture-private-adapter",
            connectable=False,
            current_mode=SimpleNamespace(value="active"),
            details=SimpleNamespace(scanner_type=SimpleNamespace(value="usb")),
            name="private fixture name",
        )
        b = SimpleNamespace(
            source="fixture-private-proxy",
            connectable=True,
            current_mode="unknown-mode-metadata",
            details=SimpleNamespace(scanner_type=SimpleNamespace(value="remote")),
        )
        selected = SimpleNamespace(time=42, rssi=-56, source=a.source, tx_power=4)
        ignored = SimpleNamespace(time=99, rssi=-51, source="unregistered-fixture")
        cache.record(
            (selected, ignored),
            scanners=2,
            at=wall,
            steady=100,
            scanner_inventory=[a, b],
        )
        first, second = cache.scanner_paths(100)
        self.assertEqual(
            first,
            {
                "source": "BLE scanner 1",
                "state": "reported",
                "at": wall,
                "check_age_s": 0,
                "selected_age_s": 58,
                "selected_count": 1,
                "selected_signal_count": 1,
                "selected_dbm": -56,
                "cached_tx_dbm": 4,
                "mode": "active",
                "scanner_type": "usb",
                "connectable": False,
            },
        )
        self.assertEqual(
            second,
            {
                "source": "BLE scanner 2",
                "state": "no_selected",
                "selected_count": 0,
                "selected_signal_count": 0,
                "at": wall,
                "check_age_s": 0,
                "scanner_type": "remote",
                "connectable": True,
            },
        )
        self.assertEqual(cache.snapshot(100)["count"], 2)

        # Re-reading the same cache after a wall adjustment must not renew a sample.
        cache.record(
            (selected,), scanners=2, at=wall - 500, steady=101, scanner_inventory=[b, a]
        )
        first, second = cache.scanner_paths(102)
        self.assertEqual(
            (first["source"], first["selected_age_s"]), ("BLE scanner 1", 60)
        )
        self.assertEqual(second["source"], "BLE scanner 2")
        expired = cache.scanner_paths(102.01)[0]
        self.assertEqual(expired["state"], "no_selected")
        self.assertNotIn("selected_age_s", expired)
        self.assertNotIn("selected_dbm", expired)
        self.assertNotIn("cached_tx_dbm", expired)
        for row in cache.scanner_paths(141):
            self.assertEqual(row["state"], "stale")
            self.assertEqual(row["check_age_s"], 40)
            self.assertFalse(
                {"mode", "scanner_type", "selected_age_s", "connectable"} & row.keys()
            )

    def test_confirmed_removal_drops_a_scanner_and_its_old_selection(self):
        a = SimpleNamespace(source="fixture-source-a", current_mode="passive")
        b = SimpleNamespace(source="fixture-source-b", current_mode="active")
        cache = BluetoothCache(enabled=True)
        old = SimpleNamespace(time=99, rssi=-60, source=a.source)
        cache.record([old], scanners=2, at=1000, steady=100, scanner_inventory=[a, b])
        cache.record([old], scanners=1, at=1005, steady=105, scanner_inventory=[b])
        [remaining] = cache.scanner_paths(105)
        self.assertEqual(
            (remaining["source"], remaining["state"]), ("BLE scanner 2", "no_selected")
        )
        cache.record([old], scanners=2, at=1006, steady=106, scanner_inventory=[a, b])
        self.assertEqual(cache.scanner_paths(106)[0]["state"], "no_selected")
        new = SimpleNamespace(time=106, rssi=-55, source=a.source)
        cache.record([new], scanners=2, at=1007, steady=107, scanner_inventory=[a, b])
        self.assertEqual(cache.scanner_paths(107)[0]["selected_age_s"], 1)

    def test_scanner_type_change_quarantines_only_ambiguous_cache_records(self):
        cache = BluetoothCache(enabled=True)
        local = SimpleNamespace(
            source="private-local", details=SimpleNamespace(scanner_type="uart")
        )
        proxy = SimpleNamespace(
            source="private-proxy", details=SimpleNamespace(scanner_type="remote")
        )
        records = [
            SimpleNamespace(source=local.source, time=99, rssi=-38, tx_power=0),
            SimpleNamespace(source=proxy.source, time=99, rssi=-62, tx_power=-10),
        ]

        def read(now, *inventory):
            cache.record(
                records,
                scanners=2,
                at=900 + now,
                steady=now,
                scanner_inventory=inventory,
            )
            return cache.snapshot(now), cache.scanner_paths(now)

        initial, rows = read(100, local, proxy)
        self.assertEqual(rows[1]["selected_dbm"], -62)
        # A proxy update can change capabilities and temporarily hide the type.
        proxy.current_mode = "active"
        proxy.connectable = True
        proxy.details.scanner_type = "unknown"
        unchanged, (_, earlier) = read(110, proxy, local)
        self.assertEqual(unchanged["scanner_revision"], initial["scanner_revision"])
        self.assertNotIn("scanner_type", earlier)
        self.assertEqual(earlier["cached_tx_dbm"], -10)

        # The same source now identifies a different transport. Even a record
        # at the exact check time cannot be assigned across that boundary.
        usb = SimpleNamespace(
            source=proxy.source, details=SimpleNamespace(scanner_type="usb")
        )
        records.append(
            SimpleNamespace(source=usb.source, time=120, rssi=-51, tx_power=8)
        )
        changed, (sibling, replacement) = read(120, usb, local)
        self.assertEqual(replacement["scanner_type"], "usb")
        self.assertEqual(replacement["state"], "no_selected")
        self.assertEqual(replacement["selected_count"], 0)
        self.assertFalse(
            {"selected_dbm", "earlier_signal_dbm", "cached_tx_dbm"} & replacement.keys()
        )
        self.assertEqual((sibling["selected_dbm"], sibling["cached_tx_dbm"]), (-38, 0))
        self.assertEqual((changed["count"], changed["unmatched_count"]), (3, 2))
        self.assertNotEqual(changed["scanner_revision"], initial["scanner_revision"])
        self.assertEqual(cache.signal_history(120)[-1]["unmatched_reports"], 1)

        records.append(
            SimpleNamespace(source=usb.source, time=121, rssi=-74, tx_power=0)
        )
        fresh, (_, current) = read(130, local, usb)
        self.assertEqual(fresh["scanner_revision"], changed["scanner_revision"])
        self.assertEqual((fresh["count"], fresh["unmatched_count"]), (4, 2))
        self.assertEqual(
            (
                current["selected_count"],
                current["selected_dbm"],
                current["cached_tx_dbm"],
            ),
            (1, -74, 0),
        )
        self.assertEqual(cache.signal_history(130)[-1]["contributing_scanners"], 1)
        self.assertNotIn("private-", repr(cache.__dict__))
        self.assertEqual(cache.snapshot(159)["unmatched_count"], 2)
        self.assertEqual(cache.snapshot(159.01)["unmatched_count"], 1)

    def test_partial_scanner_type_conflict_survives_missing_details_until_confirmation(
        self,
    ):
        cache = BluetoothCache(enabled=True)
        scanner = SimpleNamespace(
            source="private-a", details=SimpleNamespace(scanner_type="usb")
        )
        other = SimpleNamespace(
            source="private-b", details=SimpleNamespace(scanner_type="remote")
        )
        record = SimpleNamespace(time=99, rssi=-56, source=scanner.source)

        def read(now, *inventory):
            cache.record(
                [record],
                scanners=2,
                at=900 + now,
                steady=now,
                scanner_inventory=inventory,
            )
            return cache.snapshot(now), cache.scanner_paths(now)[0]

        before, _ = read(100, scanner, other)
        scanner.details.scanner_type = "uart"
        partial, row = read(110, scanner)
        self.assertNotIn("scanner_revision", partial)
        self.assertNotIn("selected_dbm", row)
        scanner.details = None
        restored, row = read(120, other, scanner)
        self.assertNotEqual(before["scanner_revision"], restored["scanner_revision"])
        self.assertEqual(restored["unmatched_count"], 1)
        self.assertEqual(row["selected_count"], 0)
        scanner.details = SimpleNamespace(scanner_type="uart")
        record.time = 121
        current, row = read(130, scanner, other)
        self.assertEqual(restored["scanner_revision"], current["scanner_revision"])
        self.assertEqual(row["selected_dbm"], -56)
        self.assertNotIn("unmatched_count", current)

    def test_rotating_scanner_type_checks_keep_the_existing_detail_budget(self):
        cache = BluetoothCache(enabled=True)
        reads = []

        class Adapter:
            def __init__(self, number):
                self.source = f"private-{number}"
                self.kind = "remote"

            @property
            def details(self):
                reads.append(self.source)
                return SimpleNamespace(scanner_type=self.kind)

        roster = [Adapter(i) for i in range(17)]
        record = SimpleNamespace(time=99, rssi=-55, source=roster[-1].source)

        def read(now, size):
            reads.clear()
            cache.record(
                [record],
                scanners=17,
                at=900 + now,
                steady=now,
                scanner_inventory=roster if now % 20 == 0 else roster[::-1],
            )
            self.assertEqual(len(reads), size)
            return cache.snapshot(now)

        first = read(100, 16)["scanner_revision"]
        self.assertEqual(read(110, 1)["scanner_revision"], first)
        self.assertEqual(cache.scanner_paths(110)[0]["selected_dbm"], -55)
        roster[-1].kind = "usb"
        self.assertEqual(read(120, 16)["scanner_revision"], first)
        changed = read(130, 1)
        self.assertNotEqual(changed["scanner_revision"], first)
        self.assertEqual(changed["unmatched_count"], 1)
        self.assertEqual(cache.scanner_paths(130)[0]["selected_count"], 0)
        self.assertEqual(read(140, 16)["unmatched_count"], 1)

    def test_scanner_revision_tracks_confirmed_registrations_only(self):
        cache = BluetoothCache(enabled=True)
        a, b, replacement = (SimpleNamespace(source=f"private-{i}") for i in range(3))

        def read(steady, inventory, count=2):
            cache.record(
                [],
                scanners=count,
                at=900 + steady,
                steady=steady,
                scanner_inventory=inventory,
            )
            report = cache.snapshot(steady)
            self.assertNotIn("private-", repr(report))
            return report.get("scanner_revision")

        # The marker is independent of every individual source key.
        with patch.object(
            observations,
            "token_bytes",
            side_effect=[bytes([i]) * 8 for i in range(1, 6)],
        ) as random:
            first = read(100, [a, b])
            self.assertEqual(first, "01" * 8)
            self.assertEqual(read(101, [b, a]), first)
            self.assertIsNone(read(102, [a, replacement, None]))
            self.assertIsNone(read(103, [a, a]))
            self.assertIsNone(read(104, None))
            self.assertEqual(read(105, [a, b]), first)
            before = cache.scanner_paths(105)
            self.assertEqual(read(106, [a, replacement]), "02" * 8)
            after = cache.scanner_paths(106)
            self.assertEqual(
                [r["source"] for r in before], [r["source"] for r in after]
            )
            self.assertEqual(read(107, [a, b]), "03" * 8)
            self.assertIsNone(read(108, [], 0))
            self.assertEqual(read(109, [a, b]), "04" * 8)
            self.assertNotIn("scanner_revision", cache.snapshot(149))
            cache.clear()
            self.assertNotIn("scanner_revision", cache.snapshot(150))
            self.assertEqual(read(151, [a, b]), "05" * 8)
            self.assertEqual(random.call_count, 5)

    def test_scanner_revision_detects_replacement_outside_the_visible_group(self):
        cache = BluetoothCache(enabled=True)
        roster = [SimpleNamespace(source=f"private-{i}") for i in range(128)]

        def read(now):
            cache.record(
                [],
                scanners=128,
                at=900 + now,
                steady=now,
                scanner_inventory=roster[::-1] if now % 2 else roster,
            )
            report = cache.snapshot(now)
            self.assertRegex(report["scanner_revision"], "^[a-f0-9]{16}$")
            return report["scanner_revision"], report["scanner_group"]

        first, group = read(100)
        self.assertEqual(group, 1)
        for group in range(2, 9):
            self.assertEqual(read(99 + group), (first, group))
        roster[-1] = SimpleNamespace(source="private-replacement")
        changed, group = read(108)
        self.assertEqual(group, 1)
        self.assertNotEqual(first, changed)
        self.assertEqual(read(109), (changed, 2))

    def test_incomplete_roster_does_not_confirm_a_removal(self):
        a = SimpleNamespace(source="fixture-source-a")
        b = SimpleNamespace(source="fixture-source-b")
        cache = BluetoothCache(enabled=True)
        old = SimpleNamespace(time=99, rssi=-60, source=b.source)
        cache.record([old], scanners=2, at=1000, steady=100, scanner_inventory=[a, b])
        cache.record([old], scanners=2, at=1005, steady=105, scanner_inventory=[a])
        present, remainder = cache.scanner_paths(105)
        self.assertEqual(
            (present["source"], remainder["state"]), ("BLE scanner 1", "partial")
        )
        self.assertIsNone(remainder["source"])
        cache.record([old], scanners=2, at=1006, steady=106, scanner_inventory=[b, a])
        self.assertEqual(cache.scanner_paths(106)[1]["selected_age_s"], 7)
        self.assertEqual(cache.scanner_paths(106)[1]["source"], "BLE scanner 2")

    def test_scanner_groups_keep_aliases_and_signal_across_reordering(self):
        cache = BluetoothCache(enabled=True)
        calls = []
        attempts = []
        roster = [
            SimpleNamespace(
                connections_in_progress=lambda i=i: attempts.append(i) or i,
                source=f"private-{i}",
                connectable=True,
                get_allocations=lambda i=i: (
                    calls.append(i) or SimpleNamespace(slots=64, free=i)
                ),
            )
            for i in range(33)
        ]
        for now, group in [(100, 1), (110, 2), (120, 3), (130, 1)]:
            calls.clear()
            cache.record(
                [SimpleNamespace(time=now - 1, rssi=-50, source=roster[-1].source)],
                scanners=len(roster),
                at=now + 1000,
                steady=now,
                scanner_inventory=roster if now % 20 == 0 else roster[::-1],
            )
            report = cache.snapshot(now)
            self.assertEqual(
                (report["scanner_group"], report["scanner_groups"], report["count"]),
                (group, 3, 1),
            )
            rows = cache.scanner_paths(now)
            expected = list(range(33))[(group - 1) * 16 : group * 16]
            self.assertEqual(calls, expected)
            self.assertEqual(attempts, expected)
            attempts.clear()
            self.assertEqual([r["connection_attempts"] for r in rows[:-1]], expected)
            self.assertEqual(
                [r["selected_count"] for r in rows[:-1]],
                [int(i == 32) for i in expected],
            )
            self.assertNotIn("selected_count", rows[-1])
            self.assertEqual(
                [r["selected_signal_count"] for r in rows[:-1]],
                [int(i == 32) for i in expected],
            )
            self.assertNotIn("selected_signal_count", rows[-1])
            self.assertEqual(
                [(r["source"], r["free_slots"], r["state"]) for r in rows[:-1]],
                [
                    (
                        f"BLE scanner {i + 1}",
                        i,
                        "reported" if i == 32 else "no_selected",
                    )
                    for i in expected
                ],
            )
            self.assertEqual((rows[-1]["source"], rows[-1]["state"]), (None, "partial"))
        points = cache.signal_history(130)
        self.assertEqual(len(points), 3)
        self.assertFalse(any(p.get("scanner_changed") for p in points))
        self.assertNotIn("private-", repr(vars(cache)))
        self.assertNotIn("scanner_group", cache.snapshot(170))

    def test_grouped_tx_requires_complete_attribution_and_unique_latest_record(self):
        cache = BluetoothCache(enabled=True)
        roster = [SimpleNamespace(source=str(i)) for i in range(17)]

        def read(now, records, inventory=roster):
            cache.record(
                records,
                scanners=17,
                at=1000 + now,
                steady=now,
                scanner_inventory=inventory,
            )
            rows = cache.scanner_paths(now)
            self.assertEqual(rows[-1]["state"], "partial")
            self.assertNotIn("cached_tx_dbm", cache.snapshot(now))
            return [
                (row["source"], row["cached_tx_dbm"])
                for row in rows
                if "cached_tx_dbm" in row
            ]

        first = SimpleNamespace(source="0", time=99, rssi=-51, tx_power=-6)
        last = SimpleNamespace(source="16", time=99, rssi=-64, tx_power=0)
        self.assertEqual(read(100, [first, last]), [("BLE scanner 1", -6)])
        self.assertEqual(read(101, [first, last]), [("BLE scanner 17", 0)])
        self.assertNotIn("cached_tx_dbm", cache.scanner_paths(141)[0])
        self.assertEqual(read(142, [first, first]), [])
        self.assertEqual(read(143, [last, SimpleNamespace(time=140, rssi=-59)]), [])
        self.assertEqual(read(144, [first], roster[:-1]), [])
        self.assertEqual(read(145, [first] + [last] * observations.MAX_BLE_RECORDS), [])
        self.assertEqual(read(146, [last]), [("BLE scanner 17", 0)])
        self.assertNotIn("cached_tx_dbm", cache.scanner_paths(159.01)[0])

    def test_group_replacement_rejects_old_selection(self):
        cache = BluetoothCache(enabled=True)
        roster = [SimpleNamespace(source=str(i)) for i in range(17)]
        for now in [100, 110, 120, 130]:
            if now == 110:
                roster[-1] = SimpleNamespace(source="replacement")
            cache.record(
                [
                    SimpleNamespace(
                        time=99 if now <= 110 else now - 1,
                        rssi=-55,
                        source=roster[-1].source,
                    )
                ],
                scanners=17,
                at=now + 1000,
                steady=now,
                scanner_inventory=roster,
            )
            if now in (110, 130):
                row, marker = cache.scanner_paths(now)
                self.assertEqual(row["source"], "BLE scanner 17")
                self.assertEqual(
                    row["state"], "no_selected" if now == 110 else "reported"
                )
                self.assertEqual(marker["state"], "partial")

    def test_scanner_group_limits_and_ambiguous_lists(self):
        cache = BluetoothCache(enabled=True)
        roster = [SimpleNamespace(source=str(i)) for i in range(129)]
        for group in range(1, 9):
            cache.record(
                [],
                scanners=128,
                at=1000 + group,
                steady=group,
                scanner_inventory=roster[:128],
            )
            self.assertEqual(cache.snapshot(group)["scanner_group"], group)
            self.assertEqual(
                cache.scanner_paths(group)[-2]["source"], f"BLE scanner {group * 16}"
            )
        for now, (items, count) in enumerate(
            [
                (roster, 129),
                (iter(roster), 128),
                (roster[:18], 17),
                (roster[:16] + roster[:1], 17),
            ],
            10,
        ):
            cache.record(
                [], scanners=count, at=1000 + now, steady=now, scanner_inventory=items
            )
            self.assertNotIn("scanner_group", cache.snapshot(now))
            rows = cache.scanner_paths(now)
            self.assertLessEqual(len(rows), 17)
            self.assertEqual(rows[-1]["state"], "partial")
        self.assertNotIn("BLE scanner 1", [row["source"] for row in rows])

    def test_partial_groups_rotate_healthy_scanners_and_keep_missing_aliases(self):
        cache = BluetoothCache(enabled=True)
        calls = []
        roster = [
            SimpleNamespace(
                source=f"private-{i}",
                connectable=True,
                get_allocations=lambda i=i: (
                    calls.append(i) or SimpleNamespace(slots=64, free=i)
                ),
            )
            for i in range(19)
        ]

        class Removed:
            @property
            def source(self):
                raise OSError("removed")

        def check(now, items, count=18):
            calls.clear()
            cache.record(
                [
                    SimpleNamespace(
                        time=now - 1, source=roster[16].source, rssi=-55, tx_power=0
                    )
                ],
                scanners=count,
                at=1000 + now,
                steady=now,
                scanner_inventory=items,
            )
            rows = cache.scanner_paths(now)
            self.assertLessEqual(len(calls), 16)
            return cache.snapshot(now), rows

        incomplete = [*roster[:17], Removed()]
        check(100, incomplete)
        report, rows = check(110, incomplete[::-1])
        self.assertEqual(calls, [16])
        self.assertEqual(report["scanner_identified"], 17)
        self.assertEqual(report["scanner_partial_group"], 2)
        self.assertNotIn("scanner_group", report)
        self.assertEqual(rows[0]["source"], "BLE scanner 17")
        self.assertEqual(rows[0]["selected_dbm"], -55)
        self.assertNotIn("cached_tx_dbm", rows[0])
        self.assertEqual(rows[-1]["state"], "partial")
        self.assertNotIn("contributing_scanners", cache.signal_history(110)[-1])

        # Two copies of a registration cannot claim either details or a selection.
        duplicate = [*roster[:18], roster[0]]
        check(120, duplicate, 19)
        self.assertEqual(calls, list(range(1, 17)))
        report, rows = check(130, duplicate, 19)
        self.assertEqual(calls, [17])
        self.assertEqual(rows[0]["source"], "BLE scanner 18")
        self.assertEqual(report["scanner_identified"], 17)
        report, rows = check(140, roster[:18])
        self.assertEqual(rows[0]["source"], "BLE scanner 1")
        self.assertNotIn("scanner_identified", report)
        report, rows = check(150, roster[:18])
        self.assertEqual(rows[0]["cached_tx_dbm"], 0)
        self.assertEqual(report["scanner_group"], 2)
        self.assertNotIn("private-", repr(vars(cache)))

    def test_mismatched_list_rotates_without_claiming_an_identified_total(self):
        cache = BluetoothCache(enabled=True)
        roster = [SimpleNamespace(source=str(i)) for i in range(18)]
        labels = set()
        for now in (100, 110):
            cache.record(
                [], scanners=19, at=now + 1000, steady=now, scanner_inventory=roster
            )
            self.assertNotIn("scanner_identified", cache.snapshot(now))
            self.assertNotIn("scanner_group", cache.snapshot(now))
            rows = cache.scanner_paths(now)
            self.assertEqual(rows[-1]["state"], "partial")
            labels.update(row["source"] for row in rows[:-1])
        self.assertEqual(len(labels), 18)

    def test_partial_rosters_reserve_aliases_until_confirmed_removal(self):
        cache = BluetoothCache(enabled=True)
        a, b, c, d = [SimpleNamespace(source=f"private-{i}") for i in range(4)]

        def check(at, roster, count):
            cache.record(
                [SimpleNamespace(time=at - 1, rssi=-56, source=c.source)],
                scanners=count,
                at=1000 + at,
                steady=at,
                scanner_inventory=roster,
            )
            return [(row["source"], row["state"]) for row in cache.scanner_paths(at)]

        with patch.object(observations, "MAX_BLE_SCANNERS", 3):
            check(100, [a, b], 2)
            self.assertEqual(
                check(105, [b, c], 3),
                [
                    ("BLE scanner 2", "no_selected"),
                    ("BLE scanner 3", "reported"),
                    (None, "partial"),
                ],
            )
            self.assertEqual(
                check(110, [d, c], 3),
                [("BLE scanner 3", "reported"), (None, "partial")],
            )
            self.assertEqual(
                check(115, [c, a, b], 3),
                [
                    ("BLE scanner 1", "no_selected"),
                    ("BLE scanner 2", "no_selected"),
                    ("BLE scanner 3", "reported"),
                ],
            )
            self.assertEqual(
                check(120, [c, d], 2),
                [("BLE scanner 1", "no_selected"), ("BLE scanner 3", "reported")],
            )
            self.assertNotIn("private-", repr(cache.__dict__))

    def test_duplicate_scanner_id_cannot_claim_a_selected_record(self):
        cache = BluetoothCache(enabled=True)
        a = SimpleNamespace(source="private-a", current_mode="active")
        clone = SimpleNamespace(source=a.source, current_mode="passive")
        b = SimpleNamespace(source="private-b", current_mode="auto")
        record = SimpleNamespace(time=99, rssi=-55, source=a.source)
        cache.record(
            [record], scanners=3, at=1000, steady=100, scanner_inventory=[a, b, clone]
        )
        self.assertEqual(cache.snapshot(100)["count"], 1)
        rows = cache.scanner_paths(100)
        self.assertEqual([row["state"] for row in rows], ["no_selected", "partial"])
        self.assertEqual(rows[0]["mode"], "auto")
        self.assertNotIn("selected_age_s", repr(rows))

    def test_custom_provider_failures_are_local_to_each_optional_field(self):
        class Offline(Exception):
            pass

        def failed(_):
            raise Offline("private proxy address")

        class Device:
            source = "usb"
            current_mode = "active"
            requested_mode = property(failed)
            details = SimpleNamespace(scanner_type="usb")
            connectable = property(failed)
            scanning = property(failed)

        class Advertisement:
            source = "usb"
            time = 99
            rssi = property(failed)
            tx_power = property(failed)

        class Proxy:
            source = "proxy"
            details = property(failed)
            current_mode = property(failed)
            connectable = True
            scanning = True
            connecting_count = property(failed)

            def get_allocations(self):
                return SimpleNamespace(slots=3, free=1)

        cache = BluetoothCache(enabled=True)
        cache.record(
            [
                Advertisement(),
                SimpleNamespace(source="proxy", time=98, rssi=-50, tx_power=0),
            ],
            scanners=2,
            at=1000,
            steady=100,
            scanner_inventory=[Device(), Proxy()],
        )
        report = cache.snapshot(100)
        self.assertEqual((report["count"], report["signal_count"]), (2, 1))
        first, second = cache.scanner_paths(100)
        self.assertEqual(
            (first["state"], first["mode"], first["scanner_type"]),
            ("reported", "active", "usb"),
        )
        self.assertTrue(
            {
                "requested_mode",
                "connectable",
                "scan_state",
                "selected_dbm",
                "cached_tx_dbm",
            }.isdisjoint(first)
        )
        self.assertEqual((second["scan_state"], second["free_slots"]), ("scanning", 1))
        self.assertEqual((second["selected_dbm"], second["cached_tx_dbm"]), (-50, 0))
        self.assertTrue({"mode", "scanner_type"}.isdisjoint(second))
        self.assertNotIn("private", repr((report, first, second)))

    def test_unreadable_source_and_failed_iterators_preserve_only_proven_data(self):
        class Offline(Exception):
            pass

        class Lost:
            time, rssi = 99, -62

            @property
            def source(self):
                raise Offline("private scanner")

        class BadTime:
            @property
            def time(self):
                raise Offline("private timestamp")

        def disconnected(first):
            yield first
            raise Offline("private device")

        cache = BluetoothCache(enabled=True)
        device = SimpleNamespace(source="a")
        valid = SimpleNamespace(source="a", time=99, rssi=-55)

        def record(readings, roster):
            cache.record(
                readings, scanners=2, at=1000, steady=100, scanner_inventory=roster
            )
            return cache.snapshot(100), cache.scanner_paths(100)

        report, paths = record([valid, Lost()], [device, Lost()])
        self.assertEqual(report["count"], 2)
        self.assertEqual([row["state"] for row in paths], ["reported", "partial"])
        self.assertNotIn("selected_dbm", paths[0])
        report, paths = record([valid], disconnected(device))
        self.assertEqual(report["count"], 1)
        self.assertEqual([row["state"] for row in paths], ["unavailable"])
        for readings in (disconnected(valid), [valid, BadTime()]):
            report, paths = record(readings, [device])
            self.assertEqual(report["state"], "unavailable")
            self.assertIsNone(report["count"])
            self.assertEqual([row["state"] for row in paths], ["unavailable"])
            self.assertEqual(cache.signal_history(100), [])
        report, paths = record([valid], [device, SimpleNamespace(source="b")])
        self.assertEqual(report["count"], 1)
        self.assertEqual([row["state"] for row in paths], ["reported", "no_selected"])

    def test_provider_read_limits_leave_borrowed_streams_open(self):
        def stream():
            for i in range(5):
                yield SimpleNamespace(time=99, rssi=-61, source=str(i))

        records, inventory = stream(), stream()
        cache = BluetoothCache(enabled=True)
        with (
            patch.object(observations, "MAX_BLE_RECORDS", 2),
            patch.object(observations, "MAX_BLE_SCANNERS", 2),
        ):
            cache.record(
                records, scanners=5, at=1000, steady=100, scanner_inventory=inventory
            )
        self.assertEqual(cache.snapshot(100)["state"], "partial")
        self.assertEqual(next(records).source, "3")
        self.assertEqual(next(inventory).source, "3")

    def test_bluetooth_provider_guards_preserve_cancellation_and_internal_errors(self):
        class Cancelled:
            @property
            def source(self):
                raise asyncio.CancelledError

        def cancelled():
            yield SimpleNamespace(time=99, rssi=-61)
            raise asyncio.CancelledError

        cache = BluetoothCache(enabled=True)
        for readings, roster in (
            ([], [Cancelled()]),
            (cancelled(), []),
            ([], cancelled()),
        ):
            with self.assertRaises(asyncio.CancelledError):
                cache.record(
                    readings, scanners=1, at=1000, steady=100, scanner_inventory=roster
                )
        with patch.object(
            observations, "_scanner_status", side_effect=RuntimeError("internal")
        ):
            with self.assertRaisesRegex(RuntimeError, "internal"):
                cache.record(
                    [],
                    scanners=1,
                    at=1000,
                    steady=100,
                    scanner_inventory=[SimpleNamespace(source="a")],
                )

    def test_optional_scanner_metadata_failure_is_local(self):
        class Scanner:
            source = "private"
            current_mode = "passive"

            @property
            def requested_mode(self):
                raise RuntimeError("proxy disconnected")

            @property
            def connectable(self):
                raise RuntimeError("proxy disconnected")

            @property
            def details(self):
                raise RuntimeError("proxy disconnected")

        cache = BluetoothCache(enabled=True)
        other = SimpleNamespace(source="other", current_mode="active")
        cache.record(
            [SimpleNamespace(time=99, rssi=-61, source=other.source)],
            scanners=2,
            at=1000,
            steady=100,
            scanner_inventory=[Scanner(), other],
        )
        rows = cache.scanner_paths(100)
        self.assertEqual([row["state"] for row in rows], ["no_selected", "reported"])
        self.assertEqual(rows[0]["mode"], "passive")
        self.assertNotIn("scanner_type", rows[0])
        self.assertNotIn("connectable", rows[0])
        self.assertNotIn("requested_mode", rows[0])

    def test_requested_and_current_modes_are_independent_across_refreshes(self):
        cache = BluetoothCache(enabled=True)
        scanner = SimpleNamespace(source="fixture")
        modes = ("active", "passive", "auto")
        values = (*modes, "private", None, [])
        now = 100
        for request in values:
            for current in values:
                with self.subTest(request=request, current=current):
                    now += 1
                    scanner.requested_mode = SimpleNamespace(value=request)
                    scanner.current_mode = current
                    cache.record(
                        [], scanners=1, at=now, steady=now, scanner_inventory=[scanner]
                    )
                    [row] = cache.scanner_paths(now)
                    self.assertEqual(row["source"], "BLE scanner 1")
                    self.assertEqual(row["state"], "no_selected")
                    self.assertEqual(
                        row.get("requested_mode"), request if request in modes else None
                    )
                    self.assertEqual(
                        row.get("mode"), current if current in modes else None
                    )
                    self.assertNotIn("private", repr(row))
                    self.assertNotIn("requested_mode", cache.snapshot(now))
                    self.assertFalse(
                        {"mode", "requested_mode"}
                        & cache.scanner_paths(now + 40)[0].keys()
                    )

    def test_scanning_status_does_not_change_selected_records_or_reveal_counters(self):
        cache = BluetoothCache(enabled=True)
        scanner = SimpleNamespace(source="fixture", current_mode="passive")
        info = SimpleNamespace(source=scanner.source, time=99, rssi=-62)
        cases = (
            (True, 0, "scanning"),
            (False, 1, "connecting"),
            (False, 2, "connecting"),
            (False, 0, "not_scanning"),
            (False, True, "not_scanning"),
            (False, "secret", "not_scanning"),
            (True, 1, None),
            (0, 0, None),
            (None, 1, None),
            (True, None, "scanning"),
        )
        for now, (scanning, pauses, expected) in enumerate(cases, 100):
            with self.subTest(scanning=scanning, pauses=pauses):
                scanner.scanning = scanning
                scanner.connecting_count = pauses
                cache.record(
                    [info], scanners=1, at=now, steady=now, scanner_inventory=[scanner]
                )
                [row] = cache.scanner_paths(now)
                self.assertEqual(row.get("scan_state"), expected)
                self.assertEqual(row["selected_age_s"], now - 99)
                self.assertEqual(row["mode"], "passive")
                self.assertNotIn("connecting_count", row)
                self.assertEqual(cache.snapshot(now)["count"], 1)
        self.assertNotIn("scan_state", cache.scanner_paths(now + 40)[0])

    def test_connection_attempts_are_independent_of_pauses_slots_and_selection(self):
        cache = BluetoothCache(enabled=True)
        calls = []

        def broken():
            raise RuntimeError("private address")

        async def unsupported():
            raise AssertionError("Only synchronous diagnostics are supported")

        scanner = SimpleNamespace(
            source="private",
            connectable=True,
            scanning=False,
            connecting_count=1,
            get_allocations=lambda: SimpleNamespace(slots=3, free=2),
        )

        def check(now, read):
            scanner.connections_in_progress = read
            cache.record(
                [], scanners=1, at=now, steady=now, scanner_inventory=[scanner]
            )
            [row] = cache.scanner_paths(now)
            self.assertNotIn("connection_attempts", cache.snapshot(now))
            self.assertNotIn("private", str(row))
            self.assertEqual(row["state"], "no_selected")
            self.assertEqual(row["scan_state"], "connecting")
            if scanner.connectable:
                self.assertEqual(row["free_slots"], 2)
            return row.get("connection_attempts")

        self.assertEqual(check(100, lambda: calls.append(1) or 0), 0)
        self.assertEqual(cache.scanner_paths(105)[0]["connection_attempts"], 0)
        self.assertNotIn("connection_attempts", cache.scanner_paths(140)[0])
        self.assertEqual(check(141, lambda: 0xFFFFFFFF), 0xFFFFFFFF)
        for now, read in enumerate(
            (
                broken,
                unsupported,
                lambda: unsupported(),
                lambda: True,
                lambda: -1,
                lambda: 2**32,
                lambda: 1.0,
                lambda: "private",
                None,
            ),
            142,
        ):
            self.assertIsNone(check(now, read))
        scanner.connectable = False
        self.assertIsNone(check(160, lambda: calls.append(2) or 1))
        self.assertEqual(calls, [1])

    def test_scanner_slots_use_only_current_anonymous_counts(self):
        cache = BluetoothCache(enabled=True)
        calls = []

        class Allocation:
            slots = 3
            free = 0

            @property
            def allocated(self):
                raise AssertionError("Connected addresses must not be read")

        allocation = Allocation()

        def read():
            calls.append(1)
            return allocation

        scanner = SimpleNamespace(
            source="private", connectable=True, get_allocations=read
        )

        def check(now):
            cache.record(
                [], scanners=1, at=now, steady=now, scanner_inventory=[scanner]
            )
            [row] = cache.scanner_paths(now)
            self.assertNotIn("free_slots", cache.snapshot(now))
            return row.get("connection_slots"), row.get("free_slots")

        self.assertEqual(check(100), (3, 0))
        self.assertEqual(cache.scanner_paths(101)[0]["free_slots"], 0)
        self.assertEqual(calls, [1])
        self.assertNotIn("connection_slots", cache.scanner_paths(140)[0])
        allocation.free = 3
        self.assertEqual(check(141), (3, 3))
        for now, (allocation.slots, allocation.free) in enumerate(
            ((0, 0), (1, 2), (4, -1), (True, 0), (4, False), (4, 1.0), (2**32, 1)), 142
        ):
            self.assertEqual(check(now), (None, None))
        scanner.connectable = False
        calls.clear()
        self.assertEqual(check(150), (None, None))
        self.assertEqual(calls, [])

    def test_broken_slot_provider_preserves_other_scanners_and_signals(self):
        class ProxyOffline(Exception):
            pass

        def broken():
            raise ProxyOffline("unloaded")

        async def unsupported():
            raise AssertionError("Only synchronous diagnostics are supported")

        cache = BluetoothCache(enabled=True)
        left = SimpleNamespace(source="left", connectable=True)
        right = SimpleNamespace(
            source="right",
            connectable=True,
            get_allocations=lambda: SimpleNamespace(slots=4, free=2),
        )
        for now, read in enumerate(
            (
                broken,
                unsupported,
                lambda: unsupported(),
                lambda: None,
                lambda: object(),
            ),
            100,
        ):
            left.get_allocations = read
            cache.record(
                [SimpleNamespace(time=now, rssi=-55, source="left")],
                scanners=2,
                at=now,
                steady=now,
                scanner_inventory=[left, right],
            )
            first, second = cache.scanner_paths(now)
            self.assertEqual(first["selected_dbm"], -55)
            self.assertTrue(first["connectable"])
            self.assertNotIn("free_slots", first)
            self.assertEqual(second["free_slots"], 2)

    def test_scanner_capability_requires_a_current_boolean_registration(self):
        cache = BluetoothCache(enabled=True)
        scanner = SimpleNamespace(source="fixture", current_mode="passive")
        for now, flag in enumerate((True, 1, False, 0, "true", None, True), 100):
            scanner.connectable = flag
            cache.record(
                [], scanners=1, at=now, steady=now, scanner_inventory=[scanner]
            )
            [row] = cache.scanner_paths(now)
            self.assertEqual(row["source"], "BLE scanner 1")
            if type(flag) is bool:
                self.assertIs(row["connectable"], flag)
            else:
                self.assertNotIn("connectable", row)
            self.assertNotIn("connectable", cache.snapshot(now))

    def test_caps_scanner_and_cache_work_without_claiming_no_match(self):
        cache = BluetoothCache(enabled=True)
        roster = [SimpleNamespace(source=f"scanner-fixture-{i}") for i in range(4)]
        inspected = []

        def reports():
            for i in range(5):
                inspected.append(i)
                yield SimpleNamespace(time=99, rssi=-59, source=roster[0].source)

        with (
            patch.object(observations, "MAX_BLE_SCANNERS", 2),
            patch.object(observations, "MAX_BLE_RECORDS", 2),
        ):
            cache.record(
                reports(), scanners=4, at=1000, steady=100, scanner_inventory=roster
            )
        self.assertEqual(inspected, [0, 1, 2])
        self.assertEqual(cache.snapshot(100)["state"], "partial")
        self.assertIsNone(cache.snapshot(100)["count"])
        first, second, overall = cache.scanner_paths(100)
        self.assertEqual(first["state"], "reported")
        self.assertEqual(second["state"], "partial")
        self.assertNotIn("selected_dbm", first)
        self.assertEqual((overall["source"], overall["state"]), (None, "partial"))

    def test_cache_with_missing_source_metadata_is_not_a_negative_match(self):
        cache = BluetoothCache(enabled=True)
        records = [SimpleNamespace(time=99, rssi=-57)]
        inventory = [SimpleNamespace(source="scanner-fixture", current_mode="passive")]
        cache.record(
            records, scanners=1, at=1000, steady=100, scanner_inventory=inventory
        )
        self.assertEqual(cache.snapshot(100)["count"], 1)
        [path] = cache.scanner_paths(100)
        self.assertEqual(path["state"], "partial")
        self.assertNotIn("selected_age_s", path)

    def test_incomplete_cache_preserves_independent_adapter_diagnostics(self):
        cache = BluetoothCache(enabled=True)
        local = SimpleNamespace(source="local", scanning=True)
        proxy = SimpleNamespace(
            source="proxy",
            scanning=False,
            connecting_count=1,
            connectable=True,
            get_allocations=lambda: SimpleNamespace(slots=3, free=0),
        )
        records = [
            SimpleNamespace(time=99, rssi=-57, source="local", tx_power=0),
            SimpleNamespace(time=99, rssi=-67),
        ]
        for limit, state in ((2, "fresh"), (1, "partial")):
            with (
                self.subTest(limit=limit),
                patch.object(observations, "MAX_BLE_RECORDS", limit),
            ):
                cache.record(
                    records,
                    scanners=2,
                    at=1000,
                    steady=100,
                    scanner_inventory=[local, proxy],
                )
                self.assertEqual(cache.snapshot(100)["state"], state)
                first, second = cache.scanner_paths(100)
                self.assertEqual(
                    (first["state"], first["scan_state"]), ("reported", "scanning")
                )
                self.assertNotIn("selected_dbm", first)
                self.assertNotIn("cached_tx_dbm", first)
                self.assertEqual(
                    (second["state"], second["scan_state"]), ("partial", "connecting")
                )
                self.assertEqual(
                    (second["free_slots"], second["connection_slots"]), (0, 3)
                )

    def test_missing_optional_scanner_registry_does_not_hide_aggregate(self):
        cache = BluetoothCache(enabled=True)
        cache.record(
            [SimpleNamespace(time=99, rssi=-57)], scanners=1, at=1000, steady=100
        )
        self.assertEqual(cache.snapshot(100)["count"], 1)
        [diagnostic] = cache.scanner_paths(100)
        self.assertEqual(
            (diagnostic["source"], diagnostic["state"]), (None, "unsupported")
        )
        cache.record([], scanners=1, at=1001, steady=101, scanner_state="unavailable")
        self.assertEqual(cache.snapshot(101)["state"], "waiting")
        self.assertEqual(cache.scanner_paths(101)[0]["state"], "unavailable")
        cache.clear()
        self.assertEqual(cache.scanner_paths(101), [])

    def test_disabled_cache_ignores_records_without_starting_a_check(self):
        cache = BluetoothCache(enabled=False)
        infos = [SimpleNamespace(time=99, rssi=-58)]
        cache.record(infos, scanners=1, at=1_800_000_000, steady=100)
        disabled = {"state": "disabled", "count": None, "scanners": None}
        self.assertEqual(cache.snapshot(100), disabled)
        self.assertEqual(cache.snapshot(140), disabled)

    def test_scanner_roster_lookup_failure_preserves_the_cache_aggregate(self):
        class Roster:
            def __iter__(self):
                raise KeyError("scanner was removed from roster")

        cache = BluetoothCache(enabled=True)
        record = SimpleNamespace(time=99, rssi=-57)
        cache.record(
            [record], scanners=1, at=1000, steady=100, scanner_inventory=Roster()
        )
        self.assertEqual(cache.snapshot(100)["count"], 1)
        [path] = cache.scanner_paths(100)
        self.assertEqual(path["state"], "unavailable")

    def test_unrenewed_check_expires_without_redating_the_result(self):
        cache = BluetoothCache(enabled=True)
        at = 1_800_000_000
        infos = [SimpleNamespace(time=99, rssi=-58, address="hidden-fixture")]
        cache.record(infos, scanners=1, at=at, steady=100)
        current = cache.snapshot(139.99)
        self.assertEqual((current["state"], current["median_dbm"]), ("fresh", -58))
        self.assertNotIn("hidden-fixture", repr(current))
        self.assertEqual(
            cache.snapshot(140),
            {"state": "stale", "count": None, "scanners": None, "measured_at": at},
        )
        cache.record([], scanners=0, at=at - 500, steady=150)
        self.assertEqual(cache.snapshot(150)["state"], "no_scanner")
        self.assertEqual(cache.snapshot(190)["state"], "stale")

    def test_disabled_and_unconfigured_paths_are_not_stale_checks(self):
        at = 1_800_000_000
        disabled = BluetoothCache(enabled=False)
        self.assertEqual(disabled.snapshot(at)["state"], "disabled")
        enabled = BluetoothCache(enabled=True)
        self.assertEqual(enabled.snapshot(at)["state"], "not_setup")
        enabled.record([], scanners=1, at=at, steady=100)
        self.assertEqual(enabled.snapshot(100)["state"], "waiting")
        enabled.clear()
        self.assertEqual(enabled.snapshot(at)["state"], "not_setup")


class CacheReaderTests(unittest.IsolatedAsyncioTestCase):
    async def test_iw_device_power_is_scoped_without_extra_commands(self):
        calls = []

        async def run(*args):
            calls.append(args)
            if args == ("dev",):
                return (
                    "phy#0\nInterface a\n channel 36 (5180 MHz), width: 80+80 MHz, center1: 5210 MHz, center2: 5775 MHz\n txpower -1.-25 dBm\n"
                    "Interface b\n MLD with links:\n - link ID  0 link addr private\n"
                    " channel 1 (2412 MHz), width: 20 MHz (no HT)\n txpower 0.00 dBm\n - link ID 14\n txpower 17.75 dBm\n"
                    " channel 1 (5955 MHz), width: 320 MHz, center1: 6105 MHz, punctured: 0xc\n"
                    " - link ID  7 link addr private\n"
                    "Interface c\n channel 0 (915 MHz), width: unknown\n txpower 2.00 dBm\n txpower 3.00 dBm\n"
                    "Interface d\n txpower 0.-09 dBm\n"
                )
            raise PermissionError

        reading = await read_wifi_cache(run)
        a, b, c, d = reading["interfaces"]
        self.assertEqual(
            a["operating_channels"], [{"frequency_mhz": 5180, "width_mhz": "80+80"}]
        )
        self.assertEqual(
            b["operating_channels"],
            [
                {"link": 0, "frequency_mhz": 2412, "width_mhz": 20},
                {"link": 14, "frequency_mhz": 5955, "width_mhz": 320},
            ],
        )
        self.assertEqual(
            b["puncturing"], [{"link": 14, "center_mhz": 6105, "bitmap": 12}]
        )
        self.assertEqual(a["channel_centers"], [{"centers_mhz": [5210, 5775]}])
        self.assertNotIn("channel_centers", b)
        self.assertEqual(c["operating_channels"], [{"frequency_mhz": 915}])
        self.assertNotIn("operating_channels", d)
        self.assertEqual(b["reported_links"], [0, 7, 14])
        self.assertNotIn("private", str(reading))
        self.assertNotIn("reported_links", a)
        self.assertEqual(a["tx_levels"], [{"mbm": -125}])
        self.assertEqual(
            b["tx_levels"], [{"link": 0, "mbm": 0}, {"link": 14, "mbm": 1775}]
        )
        self.assertNotIn("tx_levels", c)
        self.assertEqual(d["tx_levels"], [{"mbm": -9}])
        self.assertNotIn("private", repr(reading))
        self.assertEqual(len(calls), 9)
        feed = RemoteWifiFeed()
        feed.accept({**reading, "source": "relay", "measured_at": 100}, 100)
        self.assertEqual(feed.summary(100)[0]["interfaces"], reading["interfaces"])
        for lines in (
            ["txpower 1.-02 dBm"],
            ["txpower 101.00 dBm"],
            ["- link ID  1", "txpower 3.00 dBm"],
            ["MLD with links:", "- link ID 15", "txpower 3.00 dBm"],
            ["MLD with links:", "- link ID 1", "txpower 3.00 dBm", "- link ID 1"],
            ["txpower 2.00 dBm", "MLD with links:", "- link ID 1"],
        ):
            self.assertEqual(observations._iw_settings(lines), ())

    async def test_iw_errors_do_not_infer_driver_capabilities(self):
        async def run(*args):
            if args == ("dev",):
                return "Interface wifi0"
            if args[2] == "scan" or error is None:
                return ""
            raise error

        for error, issue in (
            (TimeoutError(), "timeout"),
            (PermissionError("private"), "unavailable"),
            (None, "no_reading"),
        ):
            with self.subTest(error=error):
                reading = await read_wifi_cache(run)
                [row] = reading["interfaces"]
                self.assertEqual(row["survey_issue"], issue)
                self.assertEqual(row["state"], "waiting")
                self.assertNotIn("private", repr(reading))

    async def test_iw_in_use_noise_requires_distinct_whole_centers(self):
        first = "Survey data from wifi0\nfrequency: 915 MHz [in use]\nnoise: -90 dBm\n"
        second = "Survey data from wifi0\nfrequency: 5180 MHz [in use]\nnoise: 0 dBm\n"
        historical = "frequency: 2412 MHz\nnoise: -99 dBm\n"
        cache = ""

        async def run(*args):
            if args == ("dev",):
                return "Interface wifi0\n ifindex 8\n wdev 0x1"
            return cache if args[2] == "scan" else second + historical + first

        result = await read_wifi_cache(run)
        [row] = result["interfaces"]
        self.assertEqual(
            row["noise_by_channel"],
            [
                {"frequency_mhz": 915, "noise_dbm": -90},
                {"frequency_mhz": 5180, "noise_dbm": 0},
            ],
        )
        self.assertEqual(row["survey"], [])
        self.assertNotIn("survey_issue", row)
        for text in (
            first + first,
            first + second + "noise: -80 dBm\n",
            first + "noise: -88 dBm\n",
        ):
            self.assertEqual(observations._survey(text, None), ([], None, ()))
        cache = "BSS private\n freq: 915.500\n signal: 80/100\n last seen: 5 ms ago"
        [row] = (await read_wifi_cache(run))["interfaces"]
        self.assertEqual(row["survey_issue"], "imprecise_frequency")
        self.assertNotIn("noise_by_channel", row)

    async def test_iw_survey_cannot_identify_sub_mhz_center(self):
        async def run(*args):
            if args == ("dev",):
                return "Interface wifi0\n ifindex 8\n wdev 0x1"
            if args[2] == "scan":
                return (
                    "BSS private\n freq: 915.500\n signal: 80/100\n last seen: 5 ms ago"
                )
            return "frequency: 915 MHz [in use]\nnoise: -90 dBm\nchannel active time: 100 ms\nchannel busy time: 20 ms"

        previous = {}
        reading = await read_wifi_cache(run, previous)
        self.assertEqual(reading["interfaces"][0]["survey"], [])
        self.assertEqual(
            reading["interfaces"][0]["survey_issue"], "imprecise_frequency"
        )
        self.assertEqual(
            reading["interfaces"][0]["channels"][0]["frequency_mhz"], 915.5
        )
        self.assertEqual(previous, {})

    async def test_iw_offset_evidence_survives_missing_signal_and_channel_limit(self):
        calls = []

        async def run(*args):
            calls.append(args)
            if args == ("dev",):
                return "Interface wifi0\n ifindex 8\n wdev 0x1"
            if args[2] == "scan":
                return cache
            return (
                "frequency: 915 MHz [in use]\nnoise: 0 dBm\n"
                f"channel active time: {active} ms\nchannel busy time: {active // 4} ms\n"
            )

        def entry(center, signal="signal: -53 dBm", age=1):
            return f"BSS private\nfreq: {center}\n{signal}\nlast seen: {age} ms ago\n"

        full = "".join(entry(mhz) for mhz in range(5000, 5256))
        previous = {}
        for step, (cache, count, ambiguous) in enumerate(
            (
                (entry("915.0"), 1, False),
                (entry("915.5", "", observations.WIFI_AGE_MS), None, True),
                (entry("915.5", "signal: 101/100"), None, True),
                (entry("915.5", "signal: unknown"), None, True),
                (full + entry("915.5"), 256, True),
                (entry("915.5", age=observations.WIFI_AGE_MS + 1), None, False),
                (entry("916.5"), 1, False),
            ),
            1,
        ):
            active = step * 100
            calls.clear()
            with self.subTest(step=step, cache_bytes=len(cache)):
                result = await read_wifi_cache(run, previous)
                [row] = result["interfaces"]
                self.assertEqual(len(calls), 3)
                self.assertEqual(result["count"], count)
                self.assertNotIn("private", json.dumps(result))
                if ambiguous:
                    self.assertEqual(row["survey"], [])
                    self.assertEqual(row["survey_issue"], "imprecise_frequency")
                    self.assertEqual(previous, {})
                else:
                    [reading] = row["survey"]
                    self.assertEqual(reading["noise_dbm"], 0)
                    if step == 7:
                        self.assertEqual(reading["busy_pct"], 25)
                    else:
                        self.assertEqual(reading["busy_issue"], "baseline")

    async def test_iw_offset_invalidates_only_the_affected_interface_group(self):
        async def run(*args):
            if args == ("dev",):
                return (
                    "Interface left\n ifindex 1\n wdev 0x1\n"
                    "Interface right\n ifindex 2\n wdev 0x2"
                )
            if args[2] == "scan":
                if step == 2 and args[1] == "left":
                    return "BSS private\nfreq: 915.500\nlast seen: 1 ms ago\n"
                return ""
            return "".join(
                f"frequency: {mhz} MHz [in use]\nnoise: -90 dBm\n"
                f"channel active time: {step * 100} ms\nchannel busy time: {step} ms\n"
                for mhz in (915, 5180)
            )

        previous = {}
        for step in range(1, 5):
            result = await read_wifi_cache(run, previous)
            left, right = result["interfaces"]
            if step == 2:
                self.assertEqual(left["survey_issue"], "imprecise_frequency")
                self.assertNotIn("noise_by_channel", left)
                self.assertNotIn("busy_by_channel", left)
            elif step == 3:
                for row in left["busy_by_channel"]:
                    self.assertEqual(row["busy_issue"], "baseline")
            elif step == 4:
                self.assertEqual(left["busy_by_channel"], right["busy_by_channel"])
            if step > 1:
                for row in right["busy_by_channel"]:
                    self.assertEqual(row["busy_ms"], 1)

    def test_busy_explanations_preserve_independent_receive_time(self):
        point = None
        for now, mhz, active, busy, rx, issue, received in (
            (1, 2412, 100, None, 1, None, None),
            (2, 2412, 110, 40, 2, "baseline", 1),
            (3, 2412, 120, 10, 4, "counters_decreased", 2),
            (4, 2412, 120, 10, 4, "no_active_time", None),
            (5, 2412, 121, 20, 5, "invalid_interval", 1),
            (6, 5180, 130, 20, 6, "channel_changed", None),
            (46, 5180, 140, 21, 7, "gap", None),
            (47, 5180, 150, 21, 8, None, 1),
        ):
            with (
                self.subTest(now=now),
                patch.object(observations, "monotonic", return_value=now),
            ):
                [row], point = observations._survey_reading(
                    nl80211.SurveyCounters(mhz, -90, active, busy, rx), point
                )
                self.assertEqual(row.get("busy_issue"), issue)
                self.assertEqual(row.get("airtime_ms", {}).get("rx"), received)
                self.assertEqual(row["busy_pct"], 0 if now == 47 else None)

    async def test_cache_and_relay_use_only_consecutive_survey_intervals(self):
        async def iw(*args):
            if args == ("dev",):
                return "" if absent else "Interface wifi0\n ifindex 8\n wdev 0x7\n"
            if args[2] == "scan":
                raise PermissionError
            return f"frequency: {mhz} MHz [in use]\nnoise: -90 dBm\nchannel active time: {active} ms\nchannel busy time: {busy} ms\n"

        for backend in ("iw", "nl80211"):
            counters = {}
            feed = RemoteWifiFeed()
            now = 1000
            last_active = last_busy = None

            for delay, mhz, active, busy, expected in (
                (10, 2412, 100, 20, None),
                (10, 2412, 200, 45, 25),
                (10, 2412, 210, 65, None),  # Busy increased faster than active.
                (10, 2412, 10, 5, None),  # Driver reset.
                (10, 5180, 110, 15, None),  # Channel change.
                (40, 5180, 210, 25, None),  # Exact stale boundary.
                (10, 5180, 310, 25, 0),
                (10, 5180, 320, 330, None),  # Impossible total cannot seed next delta.
                (10, 5180, 420, 340, None),
                (10, None, 0, 0, None),
                (10, 5180, 520, 350, None),
                (10, 5180, 10520, 351, 0.01),
                (10, 5180, 20520, 10350, 99.99),
                (10, 5180, 30520, 20350, 100),
                (10, 5180, 30523, 20351, 100 / 3),
                (10, 5180, 30523 + 2**32, 20352, None),
            ):
                now += delay
                absent = mhz is None
                with (
                    self.subTest(backend=backend, at=now),
                    patch.object(observations, "monotonic", return_value=now),
                ):
                    if backend == "iw":
                        reading = await read_wifi_cache(iw, counters)
                    else:
                        snaps = (
                            []
                            if absent
                            else [
                                nl80211.InterfaceSnapshot(
                                    8,
                                    None,
                                    nl80211.SurveyCounters(mhz, -90, active, busy),
                                    7,
                                )
                            ]
                        )
                        with patch.object(
                            nl80211,
                            "read_snapshot",
                            return_value=nl80211.CacheSnapshot(snaps, len(snaps)),
                        ) as read:
                            reading = await observations._read_native_cache(counters)
                            read.assert_called_once_with(deadline=None, offset=0)
                    feed.accept(dict(reading, source="relay", measured_at=now), now)
                    [remote] = feed.summary(now)
                    self.assertEqual(remote["interfaces"], reading["interfaces"])
                    self.assertIsNone(remote["count"])
                    if absent:
                        self.assertEqual(remote["state"], "no_interface")
                        self.assertFalse(counters)
                    else:
                        self.assertEqual(remote["state"], "unavailable")
                        [survey] = remote["interfaces"][0]["survey"]
                        self.assertEqual(survey["noise_dbm"], -90)
                        self.assertEqual(survey["busy_pct"], expected)
                        if expected is None:
                            self.assertNotIn("busy_ms", survey)
                            self.assertNotIn("active_ms", survey)
                        else:
                            self.assertEqual(survey["busy_ms"], busy - last_busy)
                            self.assertEqual(survey["active_ms"], active - last_active)
                    last_active, last_busy = active, busy
            self.assertFalse(feed.summary(now + 46)[0]["interfaces"])

    async def test_iw_survey_follows_radio_even_without_exposing_phy(self):
        async def run(*args):
            if args == ("dev",):
                return header + "Interface wifi0\n ifindex 8\n wdev 0x7\n"
            if args[2] == "scan":
                return ""
            return (
                "frequency: 2412 MHz [in use]\nnoise: -90 dBm\n"
                f"channel active time: {tick * 100} ms\nchannel busy time: {tick * 20} ms\n"
            )

        previous = {}
        last_header = None
        tick = 0
        for header in ("phy#0\n", "phy#0\n", "phy#8\n", "phy#8\n", "", "", "phy#0\n"):
            tick += 1
            result = await read_wifi_cache(run, previous)
            [row] = result["interfaces"]
            self.assertNotIn("local_phy", row)
            [survey] = row["survey"]
            self.assertEqual(survey["noise_dbm"], -90)
            self.assertEqual(survey["busy_pct"], 20 if header == last_header else None)
            last_header = header
            self.assertEqual(survey["frequency_mhz"], 2412)
            self.assertEqual(len(previous), 1)

    async def test_iw_ambiguous_channel_and_replaced_device_break_continuity(self):
        identity = "wdev 0x7"
        extra = ""
        active = 100

        async def run(*args):
            if args == ("dev",):
                return f"Interface wifi0\n ifindex 8\n {identity}\n"
            if args[2] == "scan":
                return CACHE.replace("wireless0", "wifi0")
            return (
                "frequency: 2412 MHz [in use]\nnoise: -90 dBm\n"
                f"channel active time: {active} ms\nchannel busy time: 20 ms\n{extra}"
            )

        previous = {}
        for case in (
            ("wdev 0x7", "", None),
            ("wdev 0x7", "", 0),
            ("wdev 0x8", "", None),
            ("", "", None),
            ("", "", None),
            ("wdev 0x8", "frequency: 5180 MHz [in use]\n", "absent"),
            ("wdev 0x8", "", None),
            ("wdev 0x8", "", 0),
        ):
            identity, extra, expected = case
            active += 100
            with self.subTest(active=active):
                result = await read_wifi_cache(run, previous)
                self.assertEqual(result["count"], 2)
                survey = result["interfaces"][0]["survey"]
                if not identity:
                    self.assertEqual(survey[0]["busy_issue"], "unknown_identity")
                self.assertEqual(
                    survey[0]["busy_pct"] if survey else "absent", expected
                )

    async def test_iw_prioritizes_different_phys_and_relays_partial_coverage(self):
        calls = []

        async def run(*args):
            if args == ("dev",):
                return "".join(
                    f"phy#{phy}\nInterface wifi{i}\n ifindex {i}\n wdev 0x{i}\n"
                    for i, phy in enumerate((0, 0, 0, 0, 1, 2), 1)
                )
            calls.append(args[1])
            return ""

        reading = await read_wifi_cache(run)
        names = ["wifi1", "wifi2", "wifi5", "wifi6"]
        self.assertEqual(reading["interface_total"], 6)
        self.assertEqual([row["name"] for row in reading["interfaces"]], names)
        self.assertCountEqual(calls, names * 2)
        feed = RemoteWifiFeed()
        report = dict(reading, source="relay", measured_at=100)
        feed.accept(report, 100)
        self.assertEqual(feed.summary(100)[0]["interface_total"], 6)
        self.assertNotIn("interface_total", feed.summary(145)[0])
        for total in (None, True, 4, 5.5, "6", 2**31):
            with (
                self.subTest(total=total),
                self.assertRaisesRegex(ValueError, "interface total"),
            ):
                feed.accept(dict(report, measured_at=146, interface_total=total), 146)
        with self.assertRaisesRegex(ValueError, "interface total"):
            feed.accept(
                dict(report, measured_at=146, interfaces=reading["interfaces"][:3]), 146
            )

    async def test_interface_continuity_is_independent_of_channel_results(self):
        async def run(*args):
            if args == ("dev",):
                return f"phy#{phy}\n Interface wifi4\n ifindex 42\n wdev {wdev:#x}\n"
            return (
                CACHE.replace("wireless0", "wifi4")
                if results and args[2] == "scan"
                else ""
            )

        previous = None
        prior_ids = {}
        contributors = []
        for tick, (phy, wdev, results, interface, channels) in enumerate(
            [
                (0, 90001, False, 1, None),
                (0, 90001, True, 1, 2),
                (0, 90001, False, 1, None),
                (0, 90002, False, 4, None),
                (0, 90002, True, 4, 5),
                (3, 90002, True, 6, 6),
                (3, 90002, True, 6, 6),
            ],
            start=1,
        ):
            ids = {}
            raw = await read_wifi_cache(run, local_ids=ids, include_phy=True)
            self.assertEqual(ids, {"wifi4": (42, wdev, phy)})
            current = observations.channel_revisions(
                raw, previous, tick, ids=ids, previous_ids=prior_ids
            )
            [row] = current["interfaces"]
            self.assertEqual(row["local_phy"], phy)
            self.assertEqual(bool(row["channels"]), results)
            self.assertEqual(row["interface_revision"], interface)
            self.assertEqual(row.get("channel_revision"), channels)
            self.assertNotIn(str(wdev), json.dumps(current))
            self.assertNotIn("interface_revision", repr(raw))
            contributors.append(observations.cache_contributors(current, ids))
            previous, prior_ids = current, ids
        self.assertNotEqual(contributors[4], contributors[5])
        self.assertEqual(contributors[5], contributors[6])
        feed = RemoteWifiFeed()
        feed.accept(dict(current, source="relay", measured_at=100), 100)
        self.assertNotIn("interface_revision", repr(feed.summary(100)))

    async def test_iw_phy_is_local_only_and_never_derived_from_the_interface_name(self):
        async def run(*args):
            if args == ("dev",):
                return (
                    "phy#0\n Interface wifi4\n Interface wifi5\n"
                    "phy#4294967296\n Interface wifi1\n"
                    "phy#9\n Interface wifi2\n Interface wifi2\n"
                )
            return ""

        local = await read_wifi_cache(run, include_phy=True)
        self.assertEqual(
            {row["name"]: row.get("local_phy") for row in local["interfaces"]},
            {"wifi4": 0, "wifi5": 0, "wifi1": None, "wifi2": None},
        )
        relay = await read_wifi_cache(run)
        self.assertNotIn("local_phy", repr(relay))
        feed = RemoteWifiFeed()
        feed.accept(dict(local, source="relay", measured_at=100), 100)
        self.assertNotIn("local_phy", repr(feed.summary(100)))

    async def test_iw_members_cover_rotation_without_exporting_private_identifiers(
        self,
    ):
        listing = "".join(
            f"phy#{i // 3}\n Interface wifi{i}\n ifindex {i}\n wdev 0x{10000 + i:x}\n"
            for i in range(1, 7)
        )
        calls = []

        async def run(*args):
            calls.append(args)
            return listing if args == ("dev",) else ""

        members = set()
        local = await read_wifi_cache(run, include_phy=True, local_members=members)
        self.assertEqual(members, {(i, 10000 + i, i // 3) for i in range(1, 7)})
        self.assertEqual(len(local["interfaces"]), 4)
        self.assertEqual(len(calls), 9)
        self.assertNotIn("10006", json.dumps(local))
        listing += "Unnamed/non-netdev interface\n wdev 0x2716\n"
        listing += "phy#3\n Interface extra\n ifindex 9\n"
        await read_wifi_cache(run, include_phy=True, local_members=members)
        self.assertEqual(members, {(i, 10000 + i, i // 3) for i in range(1, 6)})
        relay = await read_wifi_cache(run, local_members=members)
        self.assertFalse(members)
        self.assertNotIn("local_phy", repr(relay))
        self.assertNotIn("inventory_matched", repr(relay))

    async def test_iw_resolves_conflicts_before_the_query_limit(self):
        calls = []
        listing = "".join(
            f"Interface wifi{i}\n ifindex {i}\n wdev 0x{i}\n" for i in range(1, 7)
        )

        async def run(*args):
            if args == ("dev",):
                return listing + conflict
            calls.append(args[1:])
            return ""

        for conflict, excluded in (
            ("Interface extra\n ifindex 1\n wdev 0x02\n", {1, 2}),
            ("Unnamed/non-netdev interface\n wdev 0x0001\n", {1}),
            ("Interface --ignored\n wdev 0x2\n", {2}),
            ("Interface wifi3\n ifindex 5\n", {3, 5}),
            ("Interface extra\n wdev 0x1\n wdev 0x4\n", {1, 4}),
        ):
            with self.subTest(conflict=conflict):
                calls.clear()
                result = await read_wifi_cache(run)
                expected = [f"wifi{i}" for i in range(1, 7) if i not in excluded][:4]
                self.assertEqual(
                    [row["name"] for row in result["interfaces"]], expected
                )
                self.assertCountEqual(
                    calls,
                    [
                        (name, kind, "dump")
                        for name in expected
                        for kind in ("scan", "survey")
                    ],
                )

    async def test_invalid_phy_heading_breaks_only_its_group_until_a_new_baseline(self):
        previous = {}
        feed = RemoteWifiFeed()
        calls = []

        async def run(*args):
            if args == ("dev",):
                return (
                    f"{heading}Interface wifi1\n ifindex 1\n wdev 0x11\n"
                    "Interface wifi2\n ifindex 2\n wdev 0x12\n"
                    "phy#0\n Interface wifi3\n ifindex 3\n wdev 0x13\n"
                )
            calls.append(args[1])
            if args[2] == "scan":
                return ""
            return (
                "frequency: 2412 MHz [in use]\n"
                f"channel active time: {now * 4} ms\nchannel busy time: {now} ms\n"
            )

        headings = ("", "", "phy#4294967296\n", "phy#?\n", "", "")
        for now, heading in enumerate(headings, 1000):
            calls.clear()
            reading = await read_wifi_cache(run, previous)
            feed.accept(dict(reading, source="relay", measured_at=now), now)
            [remote] = feed.summary(now)
            self.assertEqual(remote["interfaces"], reading["interfaces"])
            rows = {row["name"]: row for row in remote["interfaces"]}
            self.assertEqual(
                rows["wifi3"]["survey"][0]["busy_pct"], 25 if now > 1000 else None
            )
            for name in ("wifi1", "wifi2"):
                if heading:
                    self.assertEqual(calls.count(name), 2)
                    self.assertEqual(
                        rows[name]["survey"][0].get("busy_issue"), "unknown_identity"
                    )
                    self.assertIsNone(rows[name]["survey"][0]["busy_pct"])
                elif now in (1000, 1004):
                    self.assertEqual(rows[name]["survey"][0]["busy_issue"], "baseline")
                else:
                    self.assertEqual(rows[name]["survey"][0]["busy_pct"], 25)
            self.assertEqual(len(previous), 1 if heading else 3)

    async def test_iw_conflict_stops_only_affected_reads_and_breaks_continuity(self):
        calls = []
        previous = {}
        feed = RemoteWifiFeed()

        async def run(*args):
            if args == ("dev",):
                return (
                    "phy#0\n Interface home\n ifindex 1\n wdev 0xa\n"
                    "phy#1\n Interface usb\n ifindex 2\n wdev 0x10000000a\n"
                    "Interface old\n ifindex 3\n" + extra
                )
            calls.append(args[1])
            if args[2] == "scan":
                return ""
            return (
                "frequency: 5180 MHz [in use]\nnoise: -90 dBm\n"
                f"channel active time: {now * 4} ms\nchannel busy time: {now} ms\n"
            )

        for now in range(1000, 1005):
            calls.clear()
            extra = (
                "Unnamed/non-netdev interface\n wdev 0x000A\n" if now == 1002 else ""
            )
            result = await read_wifi_cache(run, previous)
            feed.accept(dict(result, source="relay", measured_at=now), now)
            [remote] = feed.summary(now)
            self.assertEqual(remote["interfaces"], result["interfaces"])
            rows = {row["name"]: row for row in remote["interfaces"]}
            self.assertEqual(list(rows), ["home", "usb", "old"])
            self.assertEqual(rows["old"]["survey"][0]["busy_issue"], "unknown_identity")
            self.assertEqual(
                rows["usb"]["survey"][0]["busy_pct"], 25 if now > 1000 else None
            )
            if extra:
                self.assertNotIn("home", calls)
                self.assertEqual(rows["home"]["state"], "unavailable")
                self.assertEqual(rows["home"]["survey_issue"], "unavailable")
                self.assertEqual(len(previous), 1)
            else:
                [survey] = rows["home"]["survey"]
                if now in (1000, 1003):
                    self.assertEqual(survey["busy_issue"], "baseline")
                else:
                    self.assertEqual(survey["busy_pct"], 25)
            self.assertNotIn("0x10000000a", json.dumps(result))

    async def test_iw_malformed_identity_is_not_a_legacy_adapter(self):
        async def run(*args):
            self.assertEqual(args, ("dev",))
            return "Interface test0\n" + fields

        for fields in (
            "ifindex 0",
            "ifindex 2147483648",
            "ifindex 2\nifindex 9",
            "wdev",
            "wdev invalid",
            "wdev 0x1 more",
            "wdev 0x10000000000000000",
        ):
            with self.subTest(fields=fields):
                result = await read_wifi_cache(run)
                self.assertEqual(result["state"], "unavailable")

    async def test_iw_checks_each_adapter_without_mixing_scan_and_survey_identity(self):
        names = ("wifi0", "usb.1", "phy-2")
        wrong_scan, wrong_survey = True, True
        active = 100

        async def run(*args):
            if args == ("dev",):
                return "".join(
                    f"Interface {name}\n ifindex {i}\n wdev 0x{i}\n"
                    for i, name in enumerate(names, 1)
                )
            name = args[1]
            if args[2] == "scan":
                text = CACHE.replace("wireless0", name)
                if wrong_scan and name == names[0]:
                    return text + CACHE.replace("wireless0", "unexpected")
                return text
            header = f"Survey data from {name}\n"
            record = (
                header + "frequency: 2412 MHz [in use]\nnoise: -90 dBm\n"
                f"channel active time: {active} ms\nchannel busy time: {active // 4} ms\n"
            )
            if wrong_survey and name == names[1]:
                return record + "Survey data from unexpected\nfrequency: 5180 MHz\n"
            return record

        previous = {}
        for step in range(4):
            wrong_scan = step == 0
            wrong_survey = step == 1
            active += 100
            result = await read_wifi_cache(run, previous)
            local, usb, other = result["interfaces"]
            self.assertEqual(result["count"], 4 if wrong_scan else 6)
            self.assertEqual(local["state"], "unavailable" if wrong_scan else "fresh")
            self.assertEqual(bool(local["channels"]), not wrong_scan)
            for row in (other, local):
                self.assertEqual(row["survey"][0]["busy_pct"], 25 if step else None)
            self.assertEqual(usb["state"], "fresh")
            if wrong_survey:
                self.assertEqual(usb["survey"], [])
                self.assertEqual(usb["survey_issue"], "unavailable")
            elif step == 3:
                self.assertEqual(usb["survey"][0]["busy_pct"], 25)
            else:
                self.assertEqual(usb["survey"][0]["busy_issue"], "baseline")
            self.assertNotIn("unexpected", json.dumps(result))
            self.assertNotIn("Private network", json.dumps(result))

    def test_iw_optional_interface_labels_require_an_exact_match(self):
        for label in (
            "",
            "(on wifi.1)",
            "(on wifi.10)",
            "(on WIFI.1)",
            "(on wifi.1",
            "(on wifi.1)(on wifi.2)",
        ):
            text = CACHE.replace("(on wireless0)", label)
            with self.subTest(label=label):
                if label in ("", "(on wifi.1)"):
                    [row] = parse_wifi_cache(text, interface="wifi.1")
                    self.assertEqual(row["count"], 2)
                else:
                    with self.assertRaises(OSError):
                        parse_wifi_cache(text, interface="wifi.1")

    def test_iw_survey_header_ends_the_previous_channel(self):
        header = "Survey data from wifi0\n"
        channel = "frequency: 2412 MHz [in use]\nnoise: -91 dBm\n"
        global_record = "channel active time: 100 ms\nchannel receive time: 60 ms\n"
        for text in (
            header + channel + header + global_record,
            header + global_record + header + channel,
            channel,
        ):
            with self.subTest(text=text):
                rows, point, levels = observations._survey(text, None)
                self.assertEqual(levels, ())
                self.assertEqual(
                    rows, [{"frequency_mhz": 2412, "noise_dbm": -91, "busy_pct": None}]
                )
                self.assertIsNone(point)

    async def test_only_reads_interfaces_and_scan_results(self):
        calls = []

        async def run(*args):
            calls.append(args)
            return (
                "phy#0\n\tInterface wifi0\n\t\ttype managed\n\tInterface --argument\n"
                if args == ("dev",)
                else CACHE.replace("wireless0", "wifi0")
            )

        reading = await read_wifi_cache(run)
        self.assertEqual(
            calls,
            [
                ("dev",),
                ("dev", "wifi0", "scan", "dump"),
                ("dev", "wifi0", "survey", "dump"),
            ],
        )
        self.assertEqual(reading["state"], "fresh")
        self.assertEqual(reading["interfaces"][0]["name"], "wifi0")
        self.assertEqual(reading["count"], 2)

    async def test_missing_tool_is_not_zero_activity(self):
        async def run(*_):
            raise FileNotFoundError

        reading = await read_wifi_cache(run)
        self.assertEqual(reading["state"], "no_iw")
        self.assertIsNone(reading["count"])

    async def test_inaccessible_cache_and_stale_cache_remain_distinct(self):
        async def run(*args):
            if args == ("dev",):
                return "Interface wifi0\nInterface wifi1\n"
            if args[1] == "wifi0":
                raise OSError
            return (
                CACHE.replace("wireless0", "wifi1")
                .replace("210", "180210")
                .replace("330", "180330")
            )

        reading = await read_wifi_cache(run)
        self.assertEqual(
            [i["state"] for i in reading["interfaces"]], ["unavailable", "waiting"]
        )
        self.assertIsNone(reading["count"])

    async def test_survey_reads_driver_noise_and_busy_delta_without_filling_missing_values(
        self,
    ):
        active, busy = 1000, 400

        async def run(*args):
            if args == ("dev",):
                return "Interface wifi0\n ifindex 8\n wdev 0x7\n"
            if args[2] == "scan":
                return ""
            return (
                "Survey data from wifi0\n\tfrequency: 2412 MHz [in use]\n"
                f"\tnoise: -95 dBm\n\tchannel active time: {active} ms\n"
                f"\tchannel busy time: {busy} ms\n"
            )

        previous = {}
        first = await read_wifi_cache(run, previous)
        self.assertEqual(
            first["interfaces"][0]["survey"],
            [
                {
                    "frequency_mhz": 2412,
                    "noise_dbm": -95,
                    "busy_pct": None,
                    "busy_issue": "baseline",
                }
            ],
        )
        active, busy = 2000, 650
        second = await read_wifi_cache(run, previous)
        self.assertEqual(second["interfaces"][0]["survey"][0]["busy_pct"], 25.0)
        self.assertEqual(second["state"], "waiting")
        active, busy = 101, 84
        reset = await read_wifi_cache(run, previous)
        self.assertIsNone(reset["interfaces"][0]["survey"][0]["busy_pct"])
