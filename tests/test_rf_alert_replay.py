"""Oracle for the offline evaluation of the production detector."""

import json
import unittest
from pathlib import Path

from benchmarks.rf_alerts import Event, replay, synthetic_report

RECEIPT = (
    Path(__file__).resolve().parents[1]
    / "benchmarks/results/rf_alert_replay_wss24.json"
)


class AlertReplayTests(unittest.TestCase):
    def test_known_onset_latency_uses_receipt_not_first_hot_frame(self):
        frames = [(-90.0,) * 4] * 8 + [(-75.0, -75.0, -90.0, -90.0)] * 4
        result = replay(frames, [Event(8, 12, 0, 2)], cadence=0.5)
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["missed"], 0)
        self.assertEqual(result["unmatched_advisories"], 0)
        self.assertEqual(result["latency_s"], [1.625])

    def test_report_gap_is_not_three_contiguous_hot_frames(self):
        frames = [(-90.0,) * 4] * 8 + [(-75.0, -75.0, -90.0, -90.0)] * 4
        result = replay(frames, [Event(8, 12, 0, 2)], cadence=0.5, missing={10})
        self.assertEqual(result["missing_reports"], 1)
        self.assertEqual(result["missed"], 1)
        self.assertEqual(result["latency_s"], [])

    def test_duplicate_missing_index_does_not_double_count_a_lost_report(self):
        result = replay([(-90.0,) * 4] * 12, [], cadence=0.5, missing=[8, 8])
        self.assertEqual(result["missing_reports"], 1)
        self.assertEqual(result["submitted_reports"], 11)

    def test_missing_index_must_belong_to_this_replay(self):
        with self.assertRaisesRegex(ValueError, "Missing report"):
            replay([(-90.0,) * 4] * 12, [], cadence=0.5, missing={12})

    def test_unlabeled_advisory_is_not_a_scored_false_alarm(self):
        frames = [(-90.0,) * 4] * 8 + [(-75.0, -75.0, -90.0, -90.0)] * 4
        unlabeled = replay(frames, None, cadence=0.5)
        labeled_empty = replay(frames, [], cadence=0.5)
        self.assertEqual(unlabeled["advisories"], labeled_empty["advisories"])
        self.assertIsNone(unlabeled["unmatched_advisories"])
        self.assertEqual(labeled_empty["outside_label_advisories"], 1)

    def test_off_band_advisory_does_not_count_as_detection(self):
        frames = [(-90.0,) * 4] * 8 + [(-90.0, -90.0, -75.0, -75.0)] * 4
        result = replay(frames, [Event(8, 12, 0, 2)], cadence=1.0)
        self.assertEqual(result["matched"], 0)
        self.assertEqual(result["missed"], 1)
        self.assertEqual(result["unmatched_advisories"], 1)
        self.assertEqual(result["outside_label_advisories"], 0)

    def test_synthetic_controls_do_not_treat_unlabeled_as_false_alarm(self):
        cases = {row["name"]: row for row in synthetic_report()["cases"]}
        self.assertGreaterEqual(cases["gradual-drift"]["exposure_s"], 30)
        self.assertEqual(cases["gradual-drift"]["unmatched_advisories"], 0)
        self.assertEqual(cases["ordinary-rise"]["outside_label_advisories"], 1)
        self.assertEqual(cases["separate-episodes"]["matched"], 2)

    def test_synthetic_replay_matches_the_published_receipt(self):
        expected = json.loads(RECEIPT.read_text(encoding="utf-8"))
        expected.pop("measured")
        self.assertEqual(synthetic_report(), expected)
