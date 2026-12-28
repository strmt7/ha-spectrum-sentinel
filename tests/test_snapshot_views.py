"""Frozen, synthetic payload comparison. Run with python -m tests.test_snapshot_views."""

import json
import unittest
import zlib
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks.snapshot_fixtures import CASES, NOW, STEADY, fixture
from custom_components.spectrum_observatory.managed_signals import SignalReports
from custom_components.spectrum_observatory.snapshots import build_snapshot


def measure(runtime, view=None, **selectors):
    with (
        patch.object(runtime.power, "detail", wraps=runtime.power.detail) as power,
        patch.object(runtime.sweeps, "detail", wraps=runtime.sweeps.detail) as survey,
    ):
        if view is not None:
            selectors["view"] = view
        data = build_snapshot(runtime, NOW, STEADY, **selectors)
        raw = json.dumps(
            data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
        return json.loads(raw), (
            len(raw),
            len(zlib.compress(raw, 6)),
            power.call_count,
            survey.call_count,
        )


class SnapshotTests(unittest.TestCase):
    def test_reject_incompatible_selectors(self):
        for view, source, sweep in (
            ("bad", None, None),
            ("summary", "a", None),
            ("survey", "a", None),
            ("power", None, "b"),
        ):
            with self.assertRaises(ValueError):
                build_snapshot(fixture("empty"), NOW, STEADY, source, sweep, view=view)

    def test_views(self):
        for case in CASES:
            with self.subTest(case=case):
                runtime = fixture(case)
                full, baseline = measure(runtime)
                self.assertEqual(baseline[2:], (1, 1))
                for view in ("summary", "power", "survey"):
                    data, cost = measure(runtime, view)
                    expected = dict(full, view=view)
                    if view != "power":
                        del expected["power"]
                    if view != "survey":
                        del expected["sweep"]
                    self.assertEqual(data, expected)
                    self.assertEqual(
                        cost[2:], (int(view == "power"), int(view == "survey"))
                    )
                    if view == "summary":
                        for key in (
                            "values_db",
                            "waterfall",
                            "segments",
                            "baseline_db",
                            "peak_hold_db",
                        ):
                            self.assertNotIn(f'"{key}"', json.dumps(data))
                        if case == "power":
                            self.assertLessEqual(cost[0] * 5, baseline[0])
                self.assertEqual(measure(runtime), (full, baseline))

    def test_inventory_workload_includes_all_adapter_details_and_no_rf_measurement(
        self,
    ):
        self.assertIn("inventory", CASES)
        runtime = fixture("inventory")
        for view in (None, "summary", "power", "survey"):
            result, _ = measure(runtime, view)
            hardware = result["wifi_hardware"]
            for key in ("antennas", "physical_radios", "interface_roles", "tx_queues"):
                self.assertEqual([row["phy"] for row in hardware[key]], list(range(6)))
            self.assertEqual(len(hardware["bands"]), 11)
            self.assertEqual(sum(row["reported"] for row in hardware["bands"]), 151)
            self.assertEqual(
                [row["phy"] for row in hardware["bands"] if "s1g" in row], [5]
            )
            self.assertFalse(result["power_sources"])
            self.assertIsNone(result["alarm"])

    def test_activity_counts_stay_paired_in_all_views(self):
        runtime = fixture("passive")
        for view in (None, "summary", "power", "survey"):
            with self.subTest(view=view):
                rows = measure(runtime, view)[0]["trends"]
                self.assertEqual(len(rows), 120)
                for row in rows:
                    self.assertEqual(
                        row, {"at": row["at"], "ble": 1, "ble_signals": 1, "wifi": None}
                    )
                self.assertEqual(measure(fixture("empty"), view)[0]["trends"], [])

    def test_clock_rollback_hides_future_activity_until_the_next_check(self):
        runtime = fixture("passive")
        for view in (None, "summary", "power", "survey"):
            with self.subTest(view=view):
                snapshot = build_snapshot(runtime, NOW - 1, STEADY, view=view)
                self.assertEqual(snapshot["trends"], [])
                self.assertEqual(snapshot["ble"]["count"], 1)
                self.assertEqual(len(runtime.trends), 120)
                self.assertEqual(len(measure(runtime, view)[0]["trends"]), 120)

    def test_signal_revision_only_accompanies_numbered_sensors_in_every_view(self):
        runtime = fixture("empty")
        revision = "1234567890abcdef"
        signals = []
        for view in (None, "summary", "power", "survey"):
            with self.subTest(view=view):
                runtime.managed_signals = None
                paths = measure(runtime, view)[0]["receiver_paths"]
                self.assertNotIn("signal_revision", paths)
                signals.clear()
                runtime.managed_signals = SimpleNamespace(
                    revision=revision, summary=lambda *args, **kwargs: signals
                )
                self.assertNotIn(
                    "signal_revision", measure(runtime, view)[0]["receiver_paths"]
                )
                signals.append({"state": "waiting", "disabled_signal": True})
                self.assertNotIn(
                    "signal_revision", measure(runtime, view)[0]["receiver_paths"]
                )
                signals[0] = {
                    "state": "waiting",
                    "source": "HA signal 1",
                    "selected": True,
                }
                paths = measure(runtime, view)[0]["receiver_paths"]
                self.assertEqual(paths["signal_revision"], revision)
                self.assertEqual(paths["version"], 1)
                self.assertNotIn(revision, json.dumps(paths["rows"]))

    def test_snapshot_clock_expires_each_signal_report_without_reviving_it(self):
        runtime = fixture("empty")
        reports = SignalReports()
        runtime.managed_signals = SimpleNamespace(
            revision="0123456789abcdef", summary=reports.summary
        )
        for at, value in ((NOW - 110, "-68"), (NOW, "-62")):
            reports.consider(
                "sensor.fixture",
                owner="fixture",
                attributes={
                    "device_class": "signal_strength",
                    "unit_of_measurement": "dBm",
                },
                value=value,
                report_at=at,
                now=NOW,
                steady=STEADY,
            )

        def read(wall_offset, elapsed):
            data = build_snapshot(
                runtime, NOW + wall_offset, STEADY + elapsed, view="summary"
            )
            self.assertEqual(
                data["receiver_paths"]["signal_revision"], "0123456789abcdef"
            )
            rows = data["receiver_paths"]["rows"]
            [row] = [r for r in rows if r["kind"] == "ha_signal"]
            return row

        self.assertEqual(
            read(0, 0)["previous_report"], {"at": NOW - 110, "signal_dbm": -68}
        )
        current = read(10, 1)
        self.assertEqual(current["signal_dbm"], -62)
        self.assertNotIn("previous_report", current)
        self.assertEqual(read(2, 2), current)
        self.assertEqual(read(119, 3), current)
        stale = read(120, 3.25)
        self.assertEqual(stale["state"], "stale")
        self.assertNotIn("signal_dbm", stale)
        self.assertNotIn("previous_report", stale)
        self.assertEqual(read(4, 3.5), stale)

    def test_selection_replacement_and_expiry(self):
        runtime = fixture("multiple")
        selected, _ = measure(runtime, "power", source="b")
        self.assertEqual(selected["power"]["values_db"][0], -80)
        self.assertIsNone(measure(runtime, "power", source="unknown")[0]["power"])
        runtime = fixture("combined")
        self.assertIsNone(
            build_snapshot(runtime, NOW + 130, STEADY + 130, view="power")["power"]
        )
        self.assertIsNone(
            build_snapshot(runtime, NOW + 130, STEADY + 130, view="survey")["sweep"]
        )
        runtime.sweeps.accept(
            dict(
                kind="sweep",
                source="wide",
                unit="dBFS",
                segments=[[1000000, 5100000, NOW + 1, [-33]]],
            ),
            NOW + 1,
            steady_now=STEADY + 1,
        )
        new = build_snapshot(
            runtime, NOW + 1, STEADY + 1, view="survey", sweep_source="wide"
        )
        self.assertEqual(new["sweep"]["bin_count"], 1)
        self.assertEqual(new["sweep"]["peak_db"], -33)


if __name__ == "__main__":
    for case in CASES:
        runtime = fixture(case)
        print(
            case,
            *(
                measure(runtime, view)[1]
                for view in (None, "summary", "power", "survey")
            ),
        )
