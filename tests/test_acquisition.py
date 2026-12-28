"""Tests for peak-hold and continuity metadata in the Home Assistant model."""

import unittest

from custom_components.spectrum_observatory.power import PowerFeed, SpectrumFrame

T0 = 1800000000


def payload(seq, *, at=None, session="run-one", values=None, peaks=None):
    data = {
        "source": "wideband",
        "measured_at": T0 + seq if at is None else at,
        "start_hz": 100_000_000,
        "step_hz": 10_000,
        "unit": "dBFS",
        "values_db": [-90] * 4 if values is None else values,
        "acquisition": {
            "mode": "continuous",
            "window_s": 0.5,
            "sequence": seq,
            "session": session,
        },
    }
    if peaks is not None:
        data["peak_hold_db"] = peaks
    return data


class AcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.feed = PowerFeed()

    def submit(self, seq, **options):
        data = payload(seq, **options)
        now = data["measured_at"]
        self.feed.accept(SpectrumFrame.from_json(data, now), now)
        return now

    def test_allows_older_collectors_and_exposes_capture_metadata(self):
        data = payload(1)
        del data["acquisition"]
        self.feed.accept(SpectrumFrame.from_json(data, T0 + 1), T0 + 1)
        self.assertIsNone(self.feed.detail("wideband", T0 + 1)["capture_mode"])
        at = self.submit(2, peaks=[-72, -40, -90, -50])
        detail = self.feed.detail("wideband", at)
        self.assertEqual(detail["peak_hold_db"], [-72, -40, -90, -50])
        self.assertEqual(detail["capture_mode"], "continuous")
        self.assertEqual(detail["capture_seconds"], 0.5)
        self.assertEqual(detail["missing_windows"], 0)

    def test_rejects_wrong_length_nonfinite_or_below_mean_peak_hold(self):
        for peaks in ([-80], [-80, -80, -80, -91], [-80, -80, -80, float("nan")]):
            with self.subTest(peaks=peaks), self.assertRaises(ValueError):
                SpectrumFrame.from_json(payload(1, peaks=peaks), T0 + 1)
        for extra in (
            {"sequence": True},
            {"session": ""},
            {"window_s": None},
            {"mode": "made-up"},
        ):
            data = payload(1)
            data["acquisition"].update(extra)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                SpectrumFrame.from_json(data, T0 + 1)

    def test_transient_peaks_do_not_trip_the_sustained_power_alert(self):
        for seq in range(1, 12):
            at = self.submit(seq, peaks=[-90, -30, -40, -90])
        self.assertIs(self.feed.alarm(at), False)

    def test_new_session_relearns_baseline_and_rejects_old_sequence(self):
        for seq in range(1, 9):
            self.submit(seq)
        with self.assertRaises(ValueError):
            self.submit(7, at=T0 + 10)
        at = self.submit(1, at=T0 + 11, session="run-two")
        self.assertIsNone(self.feed.alarm(at))
        self.assertEqual(len(self.feed.detail("wideband", at)["waterfall"]), 1)

    def test_gap_leaves_waterfall_before_it_leaves_session_totals(self):
        self.submit(1)
        for seq in range(4, 52):
            at = self.submit(seq)
        view = self.feed.detail("wideband", at)
        self.assertEqual(len(view["waterfall"]), 48)
        self.assertEqual(view["waterfall"][0]["missing_before"], 2)
        view = self.feed.detail("wideband", self.submit(52))
        self.assertEqual(view["missing_windows"], 2)
        self.assertFalse(any(row["missing_before"] for row in view["waterfall"]))
        view = self.feed.detail("wideband", self.submit(1, at=T0 + 53, session="new"))
        self.assertEqual(view["missing_windows"], 0)

    def test_sequence_gap_breaks_sustained_streak_and_marks_waterfall(self):
        for seq in range(1, 9):
            self.submit(seq)
        rise = [-90, -50, -50, -90]
        for seq in (9, 10, 13):
            at = self.submit(seq, values=rise)
        self.assertIs(self.feed.alarm(at), False)
        view = self.feed.detail("wideband", at)
        self.assertEqual(view["missing_windows"], 2)
        self.assertEqual(view["waterfall"][-1]["missing_before"], 2)
        self.assertEqual(self.feed.summary(at)[0]["missing_windows"], 2)
        self.submit(14, values=rise)
        self.assertIs(self.feed.alarm(self.submit(15, values=rise)), True)
