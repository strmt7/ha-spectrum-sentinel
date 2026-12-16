"""Fixture tests of read-only Wi-Fi and BLE observation adapters."""

import unittest
from types import SimpleNamespace

from custom_components.spectrum_observatory.observations import (
    BluetoothCache,
    bluetooth_summary,
    parse_wifi_cache,
    read_wifi_cache,
    wifi_channel,
)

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

    def test_bluetooth_rejects_stale_entries_and_invalid_rssi(self):
        infos = [
            SimpleNamespace(time=99, rssi=-40, address="private-1"),
            SimpleNamespace(time=87, rssi=-60, address="private-2"),
            SimpleNamespace(time=1, rssi=-8, address="private-3"),
            SimpleNamespace(time=95, rssi=127, address="private-4"),
        ]
        self.assertEqual(
            bluetooth_summary(infos, scanners=2, now=100),
            {
                "state": "fresh",
                "count": 2,
                "scanners": 2,
                "median_dbm": -50.0,
                "strongest_dbm": -40,
            },
        )
        self.assertEqual(bluetooth_summary([], scanners=2, now=100)["state"], "waiting")
        self.assertEqual(
            bluetooth_summary(infos, scanners=0, now=100)["state"], "no_scanner"
        )


class BluetoothCheckTests(unittest.TestCase):
    def test_disabled_cache_ignores_records_without_starting_a_check(self):
        cache = BluetoothCache(enabled=False)
        infos = [SimpleNamespace(time=99, rssi=-58)]
        cache.record(infos, scanners=1, at=1_800_000_000, steady=100)
        disabled = {"state": "disabled", "count": None, "scanners": None}
        self.assertEqual(cache.snapshot(100), disabled)
        self.assertEqual(cache.snapshot(140), disabled)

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
    async def test_only_reads_interfaces_and_scan_results(self):
        calls = []

        async def run(*args):
            calls.append(args)
            return (
                "phy#0\n\tInterface wifi0\n\t\ttype managed\n\tInterface --argument\n"
                if args == ("dev",)
                else CACHE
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
            return CACHE.replace("210", "180210").replace("330", "180330")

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
                return "Interface wifi0\n"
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
            [{"frequency_mhz": 2412, "noise_dbm": -95, "busy_pct": None}],
        )
        active, busy = 2000, 650
        second = await read_wifi_cache(run, previous)
        self.assertEqual(second["interfaces"][0]["survey"][0]["busy_pct"], 25.0)
        self.assertEqual(second["state"], "waiting")
        active, busy = 101, 84
        reset = await read_wifi_cache(run, previous)
        self.assertIsNone(reset["interfaces"][0]["survey"][0]["busy_pct"])
