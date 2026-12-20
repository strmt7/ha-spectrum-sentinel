"""Hardware-independent input/output contracts for both companion collectors."""

import math
import unittest

import numpy as np

from collectors.soapy_rx import make_frame
from collectors.upload import collector_url
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed


class CollectorContractTests(unittest.TestCase):
    def test_wifi_relay_future_clock_skew_does_not_extend_display_freshness(self):
        feed = RemoteWifiFeed()
        body = {
            "kind": "wifi_cache",
            "source": "fixture",
            "measured_at": 5004,
            "state": "no_interface",
            "interfaces": [],
        }
        feed.accept(body, 5000)
        self.assertEqual(feed.summary(5044)[0]["state"], "no_interface")
        self.assertEqual(feed.summary(5046)[0]["state"], "stale")

    def test_fft_places_full_scale_tone_in_correct_rf_bin(self):
        n = 128
        center = 100_000_000
        rate = 128_000
        signal = np.exp(2j * math.pi * 10 * np.arange(n) / n).astype(np.complex64)
        frame = make_frame(np.stack([signal] * 4), "receiver", center, rate, 5000)
        peak_bin = np.argmax(frame["values_db"])
        peak_hz = frame["start_hz"] + peak_bin * frame["step_hz"]
        self.assertEqual(peak_hz, 100_010_000)
        self.assertAlmostEqual(frame["values_db"][peak_bin], 0, delta=0.02)
        self.assertEqual(frame["unit"], "dBFS")
        self.assertLess(len(frame["values_db"]), n)

    def test_zero_input_is_finite(self):
        frame = make_frame(
            np.zeros((1, 128), np.complex64), "receiver", 100e6, 1e6, 5000
        )
        self.assertTrue(
            all(math.isfinite(value) and value < -130 for value in frame["values_db"])
        )

    def test_rejects_insecure_or_credential_bearing_upload_url(self):
        for url in (
            "http://host.example",
            "https://pass@host.example/",
            "https://host.example/?secret=x",
            "https://host.example#fragment",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                collector_url(url)
        self.assertEqual(
            collector_url("https://host.example/"),
            "https://host.example/api/spectrum_observatory/power",
        )
        self.assertEqual(
            collector_url("http://127.0.0.1:8123/", True),
            "http://127.0.0.1:8123/api/spectrum_observatory/power",
        )

    def test_channel_times_require_one_consistent_interval(self):
        from custom_components.spectrum_observatory.remote_wifi import _survey

        row = {
            "frequency_mhz": 2412,
            "channel_times_ms": {"active": 100, "ext_busy": 0},
        }
        [clean] = _survey([row])
        self.assertEqual(clean["channel_times_ms"], row["channel_times_ms"])
        self.assertIsNot(clean["channel_times_ms"], row["channel_times_ms"])
        for invalid in (
            {"airtime_ms": {"active": 99, "rx": 1}},
            {"active_ms": 99, "busy_ms": 5},
            {"busy_issue": "gap"},
            {"channel_scan_ms": {"active": 99, "scan": 0}},
            {"channel_scan_ms": {"active": 100, "scan": False}},
            {"channel_scan_ms": {"active": 100, "scan": 101}},
            {"channel_scan_ms": {"active": 100, "scan": -1}},
            {"channel_scan_ms": {"active": 100, "rx": 0}},
            {"channel_times_ms": {"active": 100, "bss_rx": False}},
            {"channel_times_ms": {"active": 100, "ext_busy": 101}},
            {"channel_times_ms": {"active": 100, "rx": 1}},
            {"channel_times_ms": {"active": 100}},
            {
                "channel_times_ms": {"active": 1.0, "ext_busy": 0},
                "active_ms": 1,
                "busy_ms": 0,
            },
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                _survey([{**row, **invalid}], backend="nl80211")

    def test_native_scan_duration_needs_an_independent_valid_channel_interval(self):
        from custom_components.spectrum_observatory.remote_wifi import _survey

        row = {"frequency_mhz": 2412, "channel_scan_ms": {"active": 100, "scan": 0}}
        [clean] = _survey([row], backend="nl80211")
        self.assertEqual(clean["channel_scan_ms"], row["channel_scan_ms"])
        self.assertIsNot(clean["channel_scan_ms"], row["channel_scan_ms"])
        for backend in (None, "iw"):
            with self.assertRaises(ValueError):
                _survey([row], backend=backend)
        for issue in ("gap", "channel_changed", "unknown_identity", "no_active_time"):
            with self.assertRaises(ValueError):
                _survey([{**row, "busy_issue": issue}], backend="nl80211")

    def test_wifi_airtime_is_independent_and_bounded(self):
        from custom_components.spectrum_observatory.remote_wifi import _survey

        row = {"frequency_mhz": 2412, "active_ms": 100, "busy_ms": 25}
        for invalid in (
            None,
            {},
            {"active": 100},
            {"active": 100, "rx": True},
            {"active": 100, "rx": 101},
            {"active": 100, "tx": -1},
            {"active": 100, "rx": 0, "extra": 1},
            {"active": 101, "tx": 5},
            {"active": 0, "tx": 0},
            {"active": 100, "tx": 1.5},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                _survey([dict(row, airtime_ms=invalid)])
        durations = {"active": 100, "rx": 40, "tx": 0}
        [clean] = _survey([dict(row, airtime_ms=durations)])
        self.assertEqual(clean["busy_pct"], 25)
        self.assertEqual(clean["airtime_ms"], durations)
        self.assertIsNot(clean["airtime_ms"], durations)

    def test_wifi_survey_durations_are_paired_and_cannot_contradict_the_rate(self):
        feed = RemoteWifiFeed()
        survey = {"frequency_mhz": 2412, "active_ms": 10000, "busy_ms": 1}
        iface = {
            "name": "radio0",
            "state": "waiting",
            "channels": [],
            "survey": [survey],
        }
        payload = {
            "source": "relay",
            "measured_at": 5000,
            "state": "waiting",
            "interfaces": [iface],
        }
        feed.accept(payload, 5000)
        payload["measured_at"] = 5001
        for changes in (
            {"busy_ms": True},
            {"active_ms": 10000.0},
            {"active_ms": 0},
            {"busy_ms": -1},
            {"busy_ms": 10001},
            {"active_ms": 2**32},
            {"busy_pct": 0},
            {"busy_pct": 100},
            {"busy_ms": None},
        ):
            iface["survey"] = [survey | changes]
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                feed.accept(payload, 5001)
        for key in ("active_ms", "busy_ms"):
            iface["survey"] = [{k: v for k, v in survey.items() if k != key}]
            with self.assertRaises(ValueError):
                feed.accept(payload, 5001)
        self.assertEqual(
            feed.summary(5001)[0]["interfaces"][0]["survey"],
            [survey | {"noise_dbm": None, "busy_pct": 0.01}],
        )

    def test_remote_wifi_recomputes_counts_and_drops_non_schema_fields(self):
        feed = RemoteWifiFeed()
        payload = {
            "kind": "wifi_cache",
            "source": "garage",
            "measured_at": 5000,
            "state": "fresh",
            "count": 9999,
            "interfaces": [
                {
                    "name": "wlan1",
                    "state": "fresh",
                    "channels": [
                        {
                            "frequency_mhz": 2462,
                            "count": 3,
                            "median_dbm": -51,
                            "strongest_dbm": -43,
                            "ssid": "discard this",
                            "channel": 999,
                        }
                    ],
                    "survey": [
                        {"frequency_mhz": 2462, "noise_dbm": -94, "busy_pct": 11.5}
                    ],
                }
            ],
        }
        feed.accept(payload, 5000)
        row = feed.summary(5000)[0]
        self.assertEqual(row["count"], 3)
        self.assertEqual(row["interfaces"][0]["channels"][0]["channel"], 11)
        self.assertEqual(row["interfaces"][0]["survey"][0]["busy_pct"], 11.5)
        self.assertNotIn("discard", repr(row))
        self.assertEqual(feed.summary(5100)[0]["state"], "stale")
        self.assertIsNone(feed.summary(5100)[0]["count"])
        with self.assertRaises(ValueError):
            feed.accept(payload, 5000)
        payload["measured_at"] = 5001
        payload["interfaces"][0]["channels"][0]["median_dbm"] = -30
        with self.assertRaises(ValueError):
            feed.accept(payload, 5001)
