"""A paused monotonic clock cannot make retained Bluetooth reports new."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.spectrum_observatory import observation_clock
from custom_components.spectrum_observatory.observations import BluetoothCache

SCANNER = SimpleNamespace(source="private-proxy", current_mode="passive")


def info(at, dbm=-61):
    return SimpleNamespace(time=at, rssi=dbm, source=SCANNER.source)


class BluetoothResumeTests(unittest.TestCase):
    def setUp(self):
        self.epoch = observation_clock.SuspendEpoch()
        self.enterContext(patch.object(observation_clock, "suspend_epoch", self.epoch))
        self.offset = self.enterContext(
            patch.object(observation_clock, "_suspend_offset", return_value=0)
        )
        self.clock = self.enterContext(patch.object(observation_clock, "time"))
        self.cache = BluetoothCache(enabled=True)

    def resume(self, steady):
        self.offset.return_value += 600
        self.clock.monotonic.return_value = steady

    def record(self, steady, *infos):
        self.cache.record(
            infos,
            scanners=1,
            scanner_inventory=[SCANNER],
            at=steady + 1000,
            steady=steady,
        )
        return self.cache.snapshot(steady)

    def test_suspend_retires_selection_count_and_history_before_next_check(self):
        self.record(100, info(99))
        old = info(109)
        old.tx_power = -8
        self.assertEqual(self.record(110, old)["advertiser_tx"]["min_dbm"], -8)
        self.assertEqual(self.cache.signal_history(110)[0]["median_dbm"], -61)
        self.resume(111)
        [path] = self.cache.scanner_paths(111)
        self.assertEqual(
            path,
            {
                "source": "BLE scanner 1",
                "state": "stale",
                "at": 1110,
                "check_age_s": None,
            },
        )
        self.assertEqual(self.cache.signal_history(111), [])
        self.assertEqual(
            self.cache.snapshot(111),
            {"state": "stale", "measured_at": 1110, "count": None, "scanners": None},
        )
        report = self.record(112, old, info(111))
        self.assertNotIn("advertiser_tx", report)
        self.assertTrue(report["window_reset"])
        self.assertEqual(report["state"], "waiting")
        self.assertIsNone(report["count"])
        self.assertEqual(self.cache.scanner_paths(112)[0]["state"], "no_selected")
        self.assertEqual(self.cache.signal_history(112), [])
        report = self.record(120, info(109, -20), info(111, -10), info(119, -73))
        self.assertEqual(
            (report["count"], report["median_dbm"], report["strongest_dbm"]),
            (1, -73, -73),
        )
        [selected] = self.cache.scanner_paths(120)
        self.assertEqual(
            (selected["source"], selected["selected_age_s"]), ("BLE scanner 1", 1)
        )
        self.assertNotIn("selected_count", selected)
        self.assertNotIn("selected_signal_count", selected)
        self.assertNotIn(SCANNER.source, repr(selected))
        [point] = self.cache.signal_history(120)
        self.assertEqual(point["count"], 1)
        self.assertEqual(point["strongest_dbm"], -73)

    def test_unmatched_totals_wait_for_a_complete_minute_after_resume(self):
        self.record(100)
        self.resume(105)
        unknown = SimpleNamespace(time=109, source="private-other", rssi=-50)
        report = self.record(110, unknown)
        self.assertTrue(report["window_reset"])
        self.assertNotIn("unmatched_count", report)
        self.assertNotIn("unmatched_signal_count", report)
        self.assertEqual(self.record(166, unknown).get("unmatched_count"), 1)
        self.cache.unavailable(1167, 167)
        self.assertNotIn("unmatched_count", self.cache.snapshot(167))

    def test_cutoff_survives_clear_recreation_unavailable_and_second_resume(self):
        self.record(100, info(99))
        self.resume(105)
        self.cache.unavailable(1106, 106)
        self.assertEqual(self.cache.snapshot(106)["state"], "unavailable")
        self.cache.clear()
        self.assertIsNone(self.record(110, info(104))["count"])
        self.cache = BluetoothCache(enabled=True)
        self.assertIsNone(self.record(115, info(105))["count"])
        self.assertEqual(self.record(120, info(119))["count"], 1)
        self.resume(121)
        self.assertIsNone(self.record(130, info(119))["count"])
        self.assertEqual(self.cache.signal_history(130), [])
        self.assertTrue(self.record(181, info(121))["window_reset"])
        normal = self.record(181.01, info(121))
        self.assertNotIn("window_reset", normal)
        self.assertEqual(normal["count"], 0)

    def test_initial_boot_and_ordinary_wall_adjustment_do_not_filter_recent_records(
        self,
    ):
        self.assertEqual(self.record(100, info(40))["count"], 1)
        self.assertIsNone(self.epoch.boundary)
        self.cache.record([info(99)], scanners=1, at=800, steady=101)
        self.assertEqual(self.cache.snapshot(101)["count"], 1)
        self.assertNotIn("window_reset", self.cache.snapshot(101))
        self.assertEqual(self.cache.signal_history(101), [])

    def test_resume_detected_elsewhere_accepts_reports_after_the_shared_boundary(self):
        self.resume(100)
        self.epoch()
        report = self.record(102, info(99, -20), info(101, 0))
        self.assertTrue(report["window_reset"])
        self.assertEqual(report["count"], 1)
        self.assertIsNone(report["strongest_dbm"])
        self.assertEqual(self.cache.scanner_paths(102)[0]["selected_age_s"], 1)
        self.assertEqual(self.cache.signal_history(102), [])
