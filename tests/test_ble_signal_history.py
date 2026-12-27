"""One observation per selected Bluetooth record, not per cache read."""

import unittest
from statistics import median
from types import SimpleNamespace

from custom_components.spectrum_observatory.observations import (
    MAX_BLE_RECORDS,
    MAX_BLE_ROSTER,
    MAX_BLE_SCANNERS,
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

    def test_signal_break_follows_new_readings_even_when_an_alias_is_reused(self):
        def check(at, roster, signals):
            records = [
                SimpleNamespace(time=at - age, rssi=dbm, source=source)
                for source, age, dbm in signals
            ]
            self.cache.record(
                iter(records),
                scanners=len(roster),
                at=1000 + at,
                steady=at,
                scanner_inventory=[SimpleNamespace(source=s) for s in roster],
            )
            history = self.cache.signal_history(at)
            for name in roster:
                self.assertNotIn(name, repr(history))
            return history[-1] if history else None

        a, b, c = "private-first", "private-second", "private-new"
        self.assertIsNone(check(100, [a, b], []))
        first = check(110, [a, b], [(a, 1, -80), (b, 1, 0)])
        self.assertNotIn("scanner_changed", first)
        same = check(120, [b, a], [(a, 2, -81), (b, 14, -41), (b, 1, -127)])
        self.assertNotIn("scanner_changed", same)
        switched = check(130, [b, a], [(b, 1, -45)])
        self.assertTrue(switched["scanner_changed"])
        self.assertEqual(switched["median_dbm"], -45)
        replaced = check(140, [a, c], [(c, 1, -55)])
        self.assertTrue(replaced["scanner_changed"])
        self.assertEqual(
            set(replaced),
            {
                "at",
                "count",
                "median_dbm",
                "strongest_dbm",
                "scanner_changed",
                "contributing_scanners",
            },
        )
        self.assertTrue(
            check(150, [a, c], [(c, 1, -55), (a, 1, -85)])["scanner_changed"]
        )
        self.assertNotIn(
            "scanner_changed", check(160, [c, a], [(a, 1, -81), (c, 1, -53)])
        )
        self.assertEqual(check(170, [a, c], []), {"at": 1170})
        self.assertNotIn("scanner_changed", check(180, [a, c], [(a, 1, -80)]))
        unknown = check(190, [a, c], [(None, 1, -75)])
        self.assertTrue(unknown["scanner_changed"])
        self.assertNotIn("contributing_scanners", unknown)
        self.assertNotIn("scanner_changed", check(200, [a, c], [(b, 1, -69)]))
        self.assertTrue(check(210, [a, c], [(c, 1, -65)])["scanner_changed"])

    def test_signal_sources_across_missing_partial_and_recovered_rosters(self):
        def read(at, source, roster):
            record = info(at - 1, -65)
            record.source = source
            self.cache.record(
                [record], scanners=2, at=at + 1000, steady=at, scanner_inventory=roster
            )
            self.assertEqual(self.cache.snapshot(at)["count"], 1)
            self.assertNotIn("private", repr(vars(self.cache)))
            rows = self.cache.signal_history(at)
            if rows:
                if roster and len(roster) == 2:
                    self.assertEqual(rows[-1]["contributing_scanners"], 1)
                else:
                    self.assertNotIn("contributing_scanners", rows[-1])
            return rows[-1].get("scanner_changed", False) if rows else False

        first = SimpleNamespace(source="private-left")
        second = SimpleNamespace(source="private-right")
        both = [first, second]
        read(100, first.source, both)
        self.assertFalse(read(110, first.source, both))
        self.assertFalse(read(120, first.source, None))
        self.assertTrue(read(130, second.source, [first]))
        rows = self.cache.scanner_paths(130)
        self.assertEqual([row["state"] for row in rows], ["no_selected", "partial"])
        self.assertFalse(read(140, second.source, both))
        self.assertTrue(read(150, first.source, None))
        self.assertEqual(self.cache.scanner_paths(150)[0]["state"], "unsupported")

    def test_optional_source_failure_keeps_signal_without_crediting_a_scanner(self):
        class Removed:
            time = 109
            rssi = -42
            reads = 0

            @property
            def source(self):
                self.reads += 1
                raise RuntimeError("scanner unloaded")

        for inventory in (None, [SimpleNamespace(source="private-scanner")]):
            self.cache.clear()
            self.check(100, [])
            removed = Removed()
            records = [removed, info(109, -52)]
            self.cache.record(
                records, scanners=1, at=1110, steady=110, scanner_inventory=inventory
            )
            self.assertEqual(removed.reads, 1)
            self.assertEqual(self.cache.snapshot(110)["count"], 2)
            self.assertEqual(self.cache.signal_history(110)[0]["median_dbm"], -47)
            self.assertNotIn("selected_dbm", self.cache.scanner_paths(110)[0])

    def test_unmatched_reports_count_new_signals_not_distinct_sources(self):
        local = SimpleNamespace(source="private-local")
        old = SimpleNamespace(source="private-removed")

        def read(at, roster, records):
            self.cache.record(
                records, scanners=2, at=1000 + at, steady=at, scanner_inventory=roster
            )
            points = self.cache.signal_history(at)
            return points[-1] if points else None

        def signal(source, at, dbm=-50):
            return SimpleNamespace(time=at, rssi=dbm, source=source)

        read(100, [local, old], [])
        new = SimpleNamespace(source="private-new")
        mixed = read(
            110,
            [new, local],
            [
                signal(local.source, 109),
                signal(old.source, 109),
                signal(old.source, 108),
                signal(None, 107),
                signal(new.source, 106),
                signal(old.source, 99),
                signal(None, 109, 127),
            ],
        )
        self.assertEqual((mixed["count"], mixed["unmatched_reports"]), (5, 3))
        self.assertNotIn("contributing_scanners", mixed)
        unknown = read(120, [local, new], [signal(None, 119)])
        self.assertEqual(unknown["unmatched_reports"], 1)
        self.assertTrue(unknown["scanner_changed"])
        for roster in ([local], None, [local, local]):
            point = read(130, roster, [signal(None, 129)])
            self.assertNotIn("unmatched_reports", point)
            self.assertNotIn("contributing_scanners", point)
            self.cache.clear()
            read(120, [local, new], [])
        known = read(130, [new, local], [signal(local.source, 129)])
        self.assertEqual(known["contributing_scanners"], 1)
        self.assertNotIn("unmatched_reports", known)
        self.assertNotIn("private-", repr(vars(self.cache)))

    def test_unmatched_minute_counts_reports_across_groups_and_expires_ties(self):
        roster = [SimpleNamespace(source=f"private-{i}") for i in range(17)]
        records = [
            SimpleNamespace(time=at, source=source, rssi=dbm)
            for at, source, dbm in (
                (40, "private-gone", -33),
                (45, "private-gone", -61),
                (45, "private-gone", 127),
                (65, "private-other", None),
                (99, roster[0].source, -55),
                (99, roster[-1].source, -47),
            )
        ]
        for group in (1, 2):
            self.cache.record(
                iter(records),
                scanners=17,
                scanner_inventory=roster,
                at=1100,
                steady=100,
            )
            for now, expected in (
                (100, (6, 4, 4, 2)),
                (100.01, (5, 3, 3, 1)),
                (105, (5, 3, 3, 1)),
                (105.01, (3, 2, 1, 0)),
                (125, (3, 2, 1, 0)),
                (125.01, (2, 2, None, None)),
            ):
                report = self.cache.snapshot(now)
                self.assertEqual(report["scanner_group"], group)
                self.assertEqual(
                    (
                        report["count"],
                        report["signal_count"],
                        report.get("unmatched_count"),
                        report.get("unmatched_signal_count"),
                    ),
                    expected,
                )
                self.assertEqual(
                    sum(
                        r.get("selected_count", 0)
                        for r in self.cache.scanner_paths(now)
                    ),
                    1,
                )
            self.assertNotIn("unmatched_count", self.cache.snapshot(140))
            self.assertNotIn("private-", repr(vars(self.cache)))

    def test_unidentified_source_stops_obscuring_readings_when_its_report_expires(self):
        scanner = info(99, -61)
        self.cache.record(
            [scanner, SimpleNamespace(time=45, rssi=None)],
            scanners=1,
            scanner_inventory=[scanner],
            at=1100,
            steady=100,
        )
        self.assertEqual(self.cache.snapshot(105).get("unmatched_count"), 1)
        self.assertNotIn("selected_count", self.cache.scanner_paths(105)[0])
        self.assertNotIn("unmatched_count", self.cache.snapshot(105.01))
        [selected] = self.cache.scanner_paths(105.01)
        self.assertEqual(selected["selected_count"], 1)
        self.assertEqual(selected["selected_dbm"], -61)
        self.assertNotIn("selected_dbm", self.cache.scanner_paths(105)[0])

    def test_returning_scanner_cannot_claim_old_reports_in_the_minute(self):
        old = info(99, -52)
        local = SimpleNamespace(source="private-local")
        for now, roster, expected in (
            (100, [local, old], None),
            (110, [local], 1),
            (120, [local, old], 1),
        ):
            self.cache.record(
                [old],
                scanners=len(roster),
                scanner_inventory=roster,
                at=now + 1000,
                steady=now,
            )
            self.assertEqual(self.cache.snapshot(now).get("unmatched_count"), expected)
        self.assertEqual(self.cache.scanner_paths(120)[1]["state"], "no_selected")
        self.cache.record(
            [old, info(124, 127)],
            scanners=2,
            scanner_inventory=[old, local],
            at=1125,
            steady=125,
        )
        returned = self.cache.scanner_paths(125)[1]
        self.assertEqual(returned["selected_count"], 1)
        self.assertEqual(returned["selected_signal_count"], 0)
        self.assertNotIn("earlier_signal_dbm", returned)
        self.assertNotIn("earlier_signal_age_s", returned)
        self.cache.record(
            [info(129, -54)],
            scanners=2,
            scanner_inventory=[old, local],
            at=1130,
            steady=130,
        )
        self.assertNotIn("unmatched_count", self.cache.snapshot(130))
        self.assertEqual(self.cache.signal_history(130)[-1]["contributing_scanners"], 1)

    def test_unknown_minute_coverage_never_becomes_a_scanner_mismatch(self):
        local = SimpleNamespace(source="private-local")
        for roster, size in (
            (None, 1),
            ([], 1),
            ([local, local], 1),
            ([local], MAX_BLE_RECORDS + 1),
        ):
            self.cache.record(
                [info(99, -46)] * MAX_BLE_RECORDS,
                scanners=1,
                scanner_inventory=[local],
                at=1100,
                steady=100,
            )
            self.assertEqual(
                self.cache.snapshot(100).get("unmatched_count"), MAX_BLE_RECORDS
            )
            self.cache.record(
                [info(109, -46)] * size,
                scanners=1,
                scanner_inventory=roster,
                at=1110,
                steady=110,
            )
            for key in ("unmatched_count", "unmatched_signal_count"):
                self.assertNotIn(key, self.cache.snapshot(110))
            self.cache.clear()

    def test_complete_roster_detects_changes_beyond_the_visible_group(self):
        roster = [SimpleNamespace(source=f"private-{i}") for i in range(MAX_BLE_ROSTER)]

        def check(at, contributors):
            records = [
                SimpleNamespace(time=at - 1, source=item.source, rssi=-55)
                for item in contributors
            ]
            self.cache.record(
                records,
                scanners=len(roster),
                at=1000 + at,
                steady=at,
                scanner_inventory=roster if at % 20 else roster[::-1],
            )
            points = self.cache.signal_history(at)
            return points[-1] if points else None

        check(100, [])
        check(110, roster[:-1])
        changed = check(120, roster[1:])
        self.assertTrue(changed.get("scanner_changed"))
        self.assertEqual(changed["contributing_scanners"], MAX_BLE_ROSTER - 1)
        same = check(130, reversed(roster[1:]))
        self.assertNotIn("scanner_changed", same)
        all_known = check(140, [*roster, roster[0]])
        self.assertEqual(all_known["count"], MAX_BLE_ROSTER + 1)
        self.assertEqual(all_known["contributing_scanners"], MAX_BLE_ROSTER)
        self.assertTrue(all_known["scanner_changed"])
        mixed = check(150, [*roster, SimpleNamespace(source="unregistered")])
        self.assertNotIn("contributing_scanners", mixed)
        self.assertEqual(mixed["count"], MAX_BLE_ROSTER + 1)
        self.assertEqual(mixed["unmatched_reports"], 1)
        self.assertTrue(mixed["scanner_changed"])
        self.assertNotIn("private-", repr(vars(self.cache)))

    def test_oversized_source_set_never_compares_an_arbitrary_prefix(self):
        def records(at, count):
            return [
                SimpleNamespace(time=at - 1, rssi=-51, source=f"private-{i}")
                for i in range(count)
            ]

        cap = MAX_BLE_SCANNERS
        self.check(100, [], scanners=cap)
        self.check(110, records(110, cap), scanners=cap)
        self.assertEqual(len(self.cache._signal_sources), cap)
        first = self.check(120, records(120, cap + 1), scanners=cap + 1)[-1]
        self.assertTrue(first["scanner_changed"])
        self.assertEqual(first["count"], cap + 1)
        self.assertEqual(self.cache._signal_sources, frozenset({None}))
        second = self.check(130, reversed(records(130, cap + 1)), scanners=cap + 1)[-1]
        self.assertNotIn("scanner_changed", second)
        self.assertNotIn("private", repr(vars(self.cache)))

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

    def test_aggregate_and_scanner_expire_together_between_checks(self):
        scanners = [
            SimpleNamespace(source=name) for name in ("private-scanner", "other")
        ]
        second = info(45, 0)
        second.source = "other"
        self.cache.record(
            iter([info(40, -20), info(40, -80), info(43, -60), second]),
            scanners=2,
            at=1100,
            steady=100,
            scanner_inventory=scanners,
        )
        initial = self.cache.snapshot(100)
        self.assertEqual(initial["count"], 4)
        self.assertEqual(initial["median_dbm"], -60)
        for now, count, middle, peak, state in (
            (100.01, 2, -60, -60, "reported"),
            (103, 2, -60, -60, "reported"),
            (103.01, 1, None, None, "no_selected"),
            (105, 1, None, None, "no_selected"),
            (105.01, 0, None, None, "no_selected"),
        ):
            with self.subTest(now=now):
                row = self.cache.snapshot(now)
                self.assertEqual(
                    (row["count"], row["median_dbm"], row["strongest_dbm"]),
                    (count, middle, peak),
                )
                self.assertEqual(row["state"], "fresh" if count else "waiting")
                self.assertEqual(row["measured_at"], 1100)
                self.assertEqual(self.cache.scanner_paths(now)[0]["state"], state)
                self.assertEqual(self.cache.signal_history(now), [])
        self.assertEqual(initial["count"], 4)
        self.assertEqual(self.cache.snapshot(140)["state"], "stale")

    def test_entity_deadlines_batch_dense_expiries_but_preserve_last_and_stale(self):
        cache = self.cache
        self.assertEqual(cache.count_update(100), (None, None))
        records = [info(40 + i / 64, -45) for i in range(MAX_BLE_RECORDS)]
        self.check(100, records)
        now = 100
        updates = []
        while True:
            count, deadline = cache.count_update(now)
            self.assertEqual(count, cache.snapshot(now)["count"])
            updates.append(count)
            if deadline is None:
                break
            self.assertGreater(deadline, now)
            if count == 0:
                self.assertEqual(deadline, 140)
            now = deadline
            self.assertLessEqual(len(updates), 42)
        self.assertEqual(updates[-2:], [0, None])
        self.assertEqual(updates[0], MAX_BLE_RECORDS)
        self.assertLessEqual(len(updates), 35)

    def test_entity_final_expiry_and_replacement(self):
        self.check(100, [info(41.25, -47)])
        count, deadline = self.cache.count_update(101.25)
        self.assertEqual(count, 1)
        self.assertGreater(deadline, 101.25)
        self.assertLessEqual(deadline, 101.251)
        self.assertEqual(self.cache.count_update(deadline), (0, 140))
        self.check(110, [info(110, -61)])
        self.assertEqual(self.cache.count_update(130), (1, 150))
        self.cache.unavailable(1130, 130)
        self.assertEqual(self.cache.count_update(131), (None, None))
        self.check(140, [], scanners=0)
        self.assertEqual(self.cache.count_update(140), (None, None))
        self.cache.clear()
        self.assertEqual(self.cache.count_update(141), (None, None))

    def test_advertiser_power_is_independent_of_scanner_attribution_and_rssi(self):
        class Record:
            time = 99
            source = "private-scanner"
            rssi = 127
            reads = 0

            def __init__(self, value):
                self.value = value

            @property
            def tx_power(self):
                self.reads += 1
                return self.value

        for roster in (None, [SimpleNamespace(source="private-scanner")]):
            records = [Record(v) for v in (0, -9, 3, 3, None, False, -127, 127)]
            with self.subTest(roster=bool(roster)):
                self.cache.record(
                    iter(records),
                    scanners=1,
                    at=1100,
                    steady=100,
                    scanner_inventory=roster,
                )
                snap = self.cache.snapshot(100)
                self.assertEqual(snap["count"], 8)
                self.assertEqual(snap["signal_count"], 0)
                self.assertEqual(
                    snap["advertiser_tx"], {"count": 4, "min_dbm": -9, "max_dbm": 3}
                )
                self.assertNotIn("cached_tx_dbm", repr(self.cache.scanner_paths(100)))
                self.assertNotIn("private", repr(snap))
                self.assertNotIn("advertiser_tx", self.cache.snapshot(140))
                self.assertTrue(all(r.reads == 1 for r in records))
                self.cache.clear()

        record = Record(0)
        self.check(100, [record])
        self.assertEqual(
            self.cache.snapshot(100)["advertiser_tx"],
            {"count": 1, "min_dbm": 0, "max_dbm": 0},
        )
        self.check(110, [record] * (MAX_BLE_RECORDS + 1))
        self.assertNotIn("advertiser_tx", self.cache.snapshot(110))
        self.check(120, [record])
        self.cache.unavailable(1130, 130)
        self.assertNotIn("advertiser_tx", self.cache.snapshot(130))

    def test_dense_expiry_matches_an_independent_window_and_retains_history(self):
        # Descending and interleaved times, repeated expirations, fractional
        # RSSI, placeholders and fresh values that outlive the cache check.
        records = [
            info(
                40 + ((i * 197) % 481) / 8,
                (0, -127, 127, -53.25, -101, -68, -99.5, 1)[i % 8],
            )
            for i in range(MAX_BLE_RECORDS)
        ]
        scanner = SimpleNamespace(source="private-present")
        for i, record in enumerate(records):
            if i % 3 == 0:
                record.source = scanner.source
            if record.time < 79 and i % 3:
                record.tx_power = i % 53 - 26
        attributed = BluetoothCache(enabled=True)
        attributed.record(
            iter(records), scanners=1, at=1100, steady=100, scanner_inventory=[scanner]
        )
        self.check(90, [])
        history = self.check(100, iter(records))
        for step in range(320):
            for delta in (0, 0.001):
                now = 100 + step / 8 + delta
                current = [r.rssi for r in records if r.time >= now - 60]
                signals = [v for v in current if v not in (0, -127, 127)]
                actual = self.cache.snapshot(now)
                self.assertEqual(actual["count"], len(current))
                self.assertEqual(actual["signal_count"], len(signals))
                unmatched = [
                    r.rssi
                    for r in records
                    if r.time >= now - 60 and r.source != scanner.source
                ]
                with_roster = attributed.snapshot(now)
                self.assertEqual(with_roster["unmatched_count"], len(unmatched))
                self.assertEqual(
                    with_roster["unmatched_signal_count"],
                    sum(v not in (0, -127, 127) for v in unmatched),
                )
                self.assertEqual(
                    attributed.activity_counts(now),
                    {"ble": len(current), "ble_signals": len(signals)},
                )
                self.assertEqual(
                    attributed.count_update(now), self.cache.count_update(now)
                )
                self.assertNotIn("unmatched_count", actual)
                self.assertEqual(actual["median_dbm"], round(median(signals), 2))
                self.assertEqual(actual["strongest_dbm"], max(signals))
                levels = [
                    r.tx_power
                    for r in records
                    if r.time >= now - 60 and hasattr(r, "tx_power")
                ]
                if levels:
                    self.assertEqual(
                        actual["advertiser_tx"],
                        {
                            "count": len(levels),
                            "min_dbm": min(levels),
                            "max_dbm": max(levels),
                        },
                    )
                else:
                    self.assertNotIn("advertiser_tx", actual)
        self.assertEqual(self.cache.signal_history(139.99), history)
        self.assertNotIn("private", repr(vars(attributed)))
        self.assertNotIn("private", repr(vars(self.cache)))
        self.cache.unavailable(1140, 140)
        self.assertEqual(self.cache.snapshot(142)["state"], "unavailable")
        self.check(150, [info(149, -45)])
        self.assertEqual(self.cache.snapshot(155)["strongest_dbm"], -45)

    def test_partial_or_replaced_check_never_reuses_expiry_schedule(self):
        self.check(100, [info(41, -45)])
        self.check(101, [info(50, -61)] * (MAX_BLE_RECORDS + 1))
        self.assertEqual(self.cache.snapshot(120)["state"], "partial")
        self.assertIsNone(self.cache.snapshot(120)["count"])
        self.check(121, [info(65, -77)])
        self.check(122, [], scanners=0)
        self.assertEqual(self.cache.snapshot(127)["state"], "no_scanner")
        self.cache.clear()
        self.assertEqual(self.cache.snapshot(128)["state"], "not_setup")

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

    def test_unavailable_le_rssi_supersedes_older_signal_but_keeps_tx(self):
        scanner = SimpleNamespace(source="private-scanner")
        older = info(99, -61)
        newer = info(101, 0x7F)
        newer.tx_power = -8
        self.check(100, [older])
        for now, records in enumerate(([older, newer], [newer, older]), 102):
            self.cache.record(
                records,
                scanners=1,
                steady=now,
                at=1000 + now,
                scanner_inventory=[scanner],
            )
            [row] = self.cache.scanner_paths(now)
            self.assertEqual(row["selected_age_s"], now - 101)
            self.assertNotIn("selected_dbm", row)
            self.assertEqual(row["cached_tx_dbm"], -8)
            self.assertEqual(self.cache.snapshot(now)["count"], 2)
            self.assertEqual(self.cache.snapshot(now)["median_dbm"], -61)
            self.assertEqual(self.cache.signal_history(now)[-1], {"at": 1000 + now})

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

    def test_absent_rssi_keeps_a_discovery_and_expires_independently(self):
        class Removed:
            time = 109
            source = "private-scanner"
            tx_power = -6

            @property
            def rssi(self):
                raise OSError("receiver removed")

        self.check(100, [])
        records = [
            SimpleNamespace(time=59, source="private-scanner"),
            info(60, -55),
            info(108, None),
            Removed(),
        ]
        self.cache.record(
            records,
            scanners=1,
            at=1110,
            steady=110,
            scanner_inventory=[SimpleNamespace(source="private-scanner")],
        )
        for now, count, signals in [
            (110, 4, 1),
            (119, 4, 1),
            (119.01, 3, 1),
            (120.01, 2, 0),
        ]:
            row = self.cache.snapshot(now)
            self.assertEqual(row["count"], count)
            self.assertEqual(row["signal_count"], signals)
            self.assertEqual(row["median_dbm"], -55 if signals else None)
        self.assertEqual(self.cache.signal_history(110), [{"at": 1110}])
        [scanner] = self.cache.scanner_paths(110)
        self.assertNotIn("selected_dbm", scanner)
        self.assertEqual(scanner["cached_tx_dbm"], -6)
        self.assertNotIn("signal_count", self.cache.snapshot(150))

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
