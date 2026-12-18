"""One observation per selected Bluetooth record, not per cache read."""

import unittest
from types import SimpleNamespace

from custom_components.spectrum_observatory.observations import (
    MAX_BLE_RECORDS,
    BluetoothCache,
)


def info(at, dbm):
    return SimpleNamespace(
        time=at, rssi=dbm, address="private-id", source="private-scanner"
    )


class SignalHistoryTests(unittest.TestCase):
    def setUp(self):
        self.cache = BluetoothCache(enabled=True)

    def check(self, steady, readings, *, at=None, scanners=1):
        self.cache.record(
            readings,
            scanners=scanners,
            at=steady + 1000 if at is None else at,
            steady=steady,
        )
        return self.cache.signal_history(steady)

    def test_newest_signal_matches_record_age_despite_ties_and_placeholders(self):
        scanners = [
            SimpleNamespace(source=name) for name in ("private-scanner", "other")
        ]
        second = info(95, -35)
        second.source = "other"
        records = [info(97, -21), info(99, -86), info(99, -65), info(99, 0), second]

        def check(rows, at):
            self.cache.record(
                iter(rows),
                scanners=2,
                at=1000 + at,
                steady=at,
                scanner_inventory=scanners,
            )
            paths = self.cache.scanner_paths(at)
            self.assertNotIn("private", repr(paths))
            return paths

        for at, order in enumerate((records, reversed(records)), 100):
            first, other = check(order, at)
            self.assertEqual(
                (first["selected_age_s"], first["selected_dbm"]), (at - 99, -65)
            )
            self.assertEqual(
                (other["selected_age_s"], other["selected_dbm"]), (at - 95, -35)
            )
        for at, rssi in enumerate((0, -127), 102):
            first, _ = check([*records, info(at, rssi)], at)
            self.assertEqual(first["selected_age_s"], 0)
            self.assertNotIn("selected_dbm", first)
        missing = info(103, -60)
        missing.source = None
        first, _ = check([*records, missing], 104)
        self.assertNotIn("selected_dbm", first)
        first, _ = check(records, 105)
        self.assertEqual(first["selected_dbm"], -65)
        self.assertNotIn("selected_dbm", self.cache.scanner_paths(145)[0])

    def test_selected_proxy_replacement_and_exact_time_boundaries(self):
        self.check(100, [], scanners=2)
        first = info(119, -64)
        second = info(119, -46)
        second.source = "second-private"
        rows = self.check(120, [first], at=1122, scanners=2)
        self.assertEqual(rows[-1]["median_dbm"], -64)
        self.assertEqual(self.check(130, [second], scanners=2)[-1], {"at": 1130})
        second.time = 135
        self.assertEqual(self.check(140, [second], scanners=2)[-1]["median_dbm"], -46)
        self.assertEqual(self.check(160.01, [info(159, -55)])[-1], {"at": 1160.01})
        self.assertEqual(self.check(170, [info(169, -45)], at=1172.01), [])
        self.check(180, [info(179, -60)], at=1182.01)
        self.assertTrue(self.cache.signal_history(219.999))
        self.assertEqual(self.cache.signal_history(220), [])
        self.assertEqual(
            self.check(220, [info(218, -66)], at=1222.01), [{"at": 1222.01}]
        )
        self.assertEqual(self.check(230, [], scanners=0), [])

    def test_only_new_records_in_the_half_open_interval_count_once(self):
        retained = info(99, -32)
        self.assertEqual(self.check(100, [retained]), [])
        sample = info(109, -55)
        rows = self.check(
            110,
            iter([retained, info(100, -23), info(101, -68), sample, info(110, -60)]),
        )
        self.assertEqual(
            rows, [{"at": 1110, "count": 3, "median_dbm": -60, "strongest_dbm": -55}]
        )
        self.assertNotIn("private", repr(rows))
        self.assertEqual(self.cache.snapshot(110)["count"], 5)
        self.assertEqual(self.check(120, [sample])[-1], {"at": 1120})
        self.assertEqual(self.cache.snapshot(120)["count"], 1)
        self.assertEqual(
            self.check(130, [info(129, -64), info(130, -69)])[-1]["median_dbm"], -66.5
        )

    def test_invalid_missing_or_ambiguous_proxy_values_do_not_draw_a_signal(self):
        self.check(100, [])
        invalid = [
            info(109, value)
            for value in (
                True,
                False,
                None,
                127,
                21,
                0,
                -127,
                -128,
                float("nan"),
                float("inf"),
            )
        ]
        invalid.extend((info(False, -45), info(111, -44), info(10, -43)))
        self.assertEqual(self.check(110, invalid), [{"at": 1110}])
        self.assertEqual(
            self.check(120, [info(111, -126), info(119, 20)])[-1]["count"], 2
        )

    def test_partial_or_failed_checks_never_supply_false_peaks(self):
        self.check(100, [])
        self.check(110, [info(109, -61)])
        self.assertEqual(
            self.check(120, (info(119, -15) for _ in range(MAX_BLE_RECORDS + 1))), []
        )
        self.assertEqual(
            self.check(130, [info(119, -15), info(129, -50)])[-1], {"at": 1130}
        )
        self.cache.unavailable(at=1140, steady=140)
        self.assertEqual(self.cache.signal_history(140), [])
        self.assertEqual(self.check(150, [info(149, -31)])[-1], {"at": 1150})
        self.assertEqual(self.check(160, [info(159, -40)])[-1]["strongest_dbm"], -40)
        self.assertEqual(self.check(170, [], scanners=0), [])
        self.assertEqual(self.check(180, [info(179, -61)])[-1], {"at": 1180})
        self.assertEqual(self.cache.signal_history(220), [])

    def test_slow_poll_makes_a_gap_and_clock_step_restarts_the_axis(self):
        self.check(100, [])
        self.check(110, [info(108, -68)])
        rows = self.check(141, [info(130, -33)])
        self.assertEqual(rows[-1], {"at": 1141})
        self.assertEqual(rows[0]["median_dbm"], -68)
        self.assertEqual(self.check(151, [info(150, -32)], at=101), [])
        self.assertEqual(self.check(161, [info(160, -38)], at=111)[-1]["count"], 1)
        self.assertEqual(self.check(171, [info(170, -63)], at=2000), [])

    def test_bounded_by_elapsed_time_and_count_and_cleared_on_unload(self):
        for now in range(140):
            rows = self.check(now, [info(now, -59)])
        self.assertEqual(len(rows), 120)
        rows[-1]["count"] = 92
        self.assertEqual(self.cache.signal_history(139)[-1]["count"], 1)
        self.assertEqual(self.check(1400, [info(1398, -56)]), [{"at": 2400}])
        self.cache.clear()
        self.assertEqual(self.cache.signal_history(1400), [])
        self.cache = BluetoothCache(enabled=False)
        self.assertEqual(self.check(1410, [info(1409, -64)]), [])

    def test_wall_steps_or_repeated_ticks_do_not_replay_a_previous_reading(self):
        self.check(100, [])
        cached = info(109, -38)
        self.check(110, [cached])
        self.assertEqual(self.check(108, [], at=1111), [])
        after = self.check(118, [cached], at=1121)
        self.assertFalse(any(row.get("count") for row in after))
        self.assertEqual(self.check(128, [info(127, -44)], at=1131)[-1]["count"], 1)
        self.assertEqual(self.cache.signal_history(127), [])

    def test_proxy_placeholders_do_not_distort_last_minute_signal_statistics(self):
        self.check(100, [])
        ambiguous = [info(105, -127), info(109, 0)]
        self.check(110, ambiguous)
        snapshot = self.cache.snapshot(110)
        self.assertEqual(snapshot["count"], 2)
        self.assertIsNone(snapshot["median_dbm"])
        self.assertIsNone(snapshot["strongest_dbm"])
        self.check(120, [*ambiguous, info(119, -59)])
        self.assertEqual(self.cache.snapshot(120)["strongest_dbm"], -59)
        self.assertEqual(self.cache.snapshot(120)["median_dbm"], -59)

    def test_return_after_expiry_does_not_restore_retired_readings(self):
        self.check(100, [])
        self.check(110, [info(109, -66)])
        self.assertTrue(self.cache.signal_history(149.999))
        self.assertFalse(self.cache.signal_history(150))
        self.assertEqual(self.check(150, [info(149, -37)]), [{"at": 1150}])
        self.assertEqual(self.check(160, [info(159, -42)])[-1]["count"], 1)

    def test_one_iteration_without_identity_or_an_extra_cache_query(self):
        class OnePass:
            calls = 0

            def __iter__(self):
                self.calls += 1
                if self.calls > 1:
                    raise AssertionError("Traversed Bluetooth discovery more than once")
                yield SimpleNamespace(time=110, rssi=-76)

        self.check(100, [])
        source = OnePass()
        self.assertEqual(self.check(110, source)[-1]["strongest_dbm"], -76)
        self.assertEqual(source.calls, 1)
