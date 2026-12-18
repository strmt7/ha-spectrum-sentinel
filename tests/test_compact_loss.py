"""Fitting must remain blind to held-out outcomes."""

import unittest

from benchmarks.compact_loss import compare, compare_leads
from benchmarks.link_loss import Observation, matched_examples


def data(flip=False):
    return [
        Observation(
            split,
            split,
            t,
            float(
                20
                if (t // 20 % 2 == 1) ^ (flip and split == "test" and t % 20 >= 10)
                else 0
            ),
        )
        for split in ("train", "test")
        for t in range(160)
    ]


class CompactLossTests(unittest.TestCase):
    def test_blind_fit_and_paired_support(self):
        normal = compare(data(), holdout="test")
        flipped = compare(data(True), holdout="test")
        self.assertEqual(normal["fit"], flipped["fit"])
        for name in ("logistic", "stump", "persistence"):
            metrics = normal["scores"][name]
            self.assertEqual(metrics["windows"], 8)
            self.assertEqual(metrics["confusion"], {"tp": 4, "tn": 4, "fp": 0, "fn": 0})
            self.assertGreater(flipped["scores"][name]["brier"], metrics["brier"])

    def test_matched_histories_exclude_gap_and_share_targets(self):
        rows = [
            Observation("s", "r", t, float(20 if 10 <= t < 15 or t == 24 else 0))
            for t in range(50)
        ]
        early, immediate = matched_examples(rows, lead=5)
        self.assertEqual([r.first_second for r in early], [0, 25])
        self.assertEqual([r.first_second for r in immediate], [5, 30])
        self.assertEqual(early[0].previous_loss, 0)
        self.assertEqual(immediate[0].previous_loss, 10)
        self.assertFalse(early[0].high_loss)
        rows[24] = Observation("s", "r", 24, 50)
        early, immediate = matched_examples(rows, lead=5)
        self.assertTrue(early[0].high_loss)
        self.assertTrue(immediate[0].high_loss)
        # A hole even in the gap invalidates the pair. Start fresh at second 13.
        del rows[12]
        early, immediate = matched_examples(rows, lead=5)
        self.assertEqual([r.first_second for r in early], [13])
        self.assertEqual([r.first_second for r in immediate], [18])
        for bad in (True, 0, -1, 11, 1.5):
            with self.assertRaises(ValueError):
                matched_examples(rows, lead=bad)

    def test_lead_control_blind_to_held_out_targets_and_gap_values(self):
        def run(*, flip=False, gap=False):
            rows = []
            for split in ("train", "test"):
                for t in range(200):
                    invert = split == "test" and (
                        (flip and t % 25 >= 15) or (gap and 10 <= t % 25 < 15)
                    )
                    high = bool(t // 25 % 2) ^ invert
                    rows.append(Observation(split, split, t, 20 if high else 0))
            return compare_leads(rows, holdout="test")

        original = run()
        labels = run(flip=True)
        changed = run(gap=True)
        self.assertEqual(original["earlier"], changed["earlier"])
        self.assertNotEqual(
            original["immediate"]["scores"], changed["immediate"]["scores"]
        )
        for name in ("earlier", "immediate"):
            self.assertEqual(original[name]["fit"], labels[name]["fit"])
            for model, metrics in original[name]["scores"].items():
                self.assertEqual(metrics["windows"], 8)
                self.assertLess(
                    metrics["brier"], labels[name]["scores"][model]["brier"]
                )

    def test_empty_split_and_single_class_refused(self):
        with self.assertRaises(ValueError):
            compare(data(), holdout="absent")
        with self.assertRaises(ValueError):
            compare(
                [row for row in data() if row.scenario == "test" or row.second < 20],
                holdout="test",
            )
