"""Frozen, synthetic payload comparison. Run with python -m tests.test_snapshot_views."""

import json
import unittest
import zlib
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.spectrum_observatory.observations import BluetoothCache
from custom_components.spectrum_observatory.power import PowerFeed, SpectrumFrame
from custom_components.spectrum_observatory.radio_telemetry import RadioTelemetry
from custom_components.spectrum_observatory.receiver_health import ReceiverWatch
from custom_components.spectrum_observatory.remote_wifi import RemoteWifiFeed
from custom_components.spectrum_observatory.snapshots import build_snapshot
from custom_components.spectrum_observatory.sweeps import SweepFeed

NOW, STEADY = 1800000000, 200
CASES = ("empty", "passive", "power", "multiple", "survey", "combined")


def fixture(case):
    power, sweeps = PowerFeed(), SweepFeed()
    watch = ReceiverWatch([], started=0)
    passive = case in ("passive", "combined")
    ble = BluetoothCache(enabled=passive)
    trends = []
    if passive:
        for i in range(-120, 1):
            t = STEADY + i * 10
            ble.record(
                [SimpleNamespace(time=t, rssi=-60)],
                scanners=1,
                at=NOW + i * 10,
                steady=t,
            )
            if i > -120:
                trends.append({"at": NOW + i * 10, "ble": 1, "wifi": None})
    if case in ("power", "multiple", "combined"):
        for source in ["a", "b"] if case == "multiple" else ["a"]:
            for i in range(-47, 1):
                frame = SpectrumFrame.from_json(
                    dict(
                        source=source,
                        measured_at=NOW + i,
                        start_hz=2400000000,
                        step_hz=20000,
                        unit="dBFS",
                        values_db=[-70.0 if source == "a" else -80.0] * 512,
                    ),
                    NOW + i,
                )
                power.accept(frame, NOW + i, steady_now=STEADY + i)
    if case in ("survey", "combined"):
        sweeps.accept(
            dict(
                kind="sweep",
                source="wide",
                unit="dBFS",
                segments=[[1000000, 5100000, NOW, [-85] * 4096]],
            ),
            NOW,
            steady_now=STEADY,
        )
    return SimpleNamespace(
        power=power,
        sweeps=sweeps,
        digest=True,
        ble=ble,
        trends=trends,
        receiver_health=lambda t: watch.snapshot(power, t, enabled=True),
        recent_rises=[],
        remote_wifi=RemoteWifiFeed(),
        radio_telemetry=RadioTelemetry(),
        _local_wifi=lambda t: None,
        wifi_hardware=None,
        wifi_link=None,
        mesh=None,
        managed_signals=None,
    )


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
