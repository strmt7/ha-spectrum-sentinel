"""Fitting must remain blind to held-out outcomes."""

import unittest

from benchmarks.compact_loss import compare
from benchmarks.link_loss import Observation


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

    def test_empty_split_and_single_class_refused(self):
        with self.assertRaises(ValueError):
            compare(data(), holdout="absent")
        with self.assertRaises(ValueError):
            compare(
                [row for row in data() if row.scenario == "test" or row.second < 20],
                holdout="test",
            )
