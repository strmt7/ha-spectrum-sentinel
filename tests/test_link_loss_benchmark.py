"""Offline evaluation must not use future rows or split the same run."""

import io
import unittest

from benchmarks import link_loss


def trace(scenario, run, offset, previous, following):
    return [
        link_loss.Observation(scenario, run, offset + i, value)
        for i, value in enumerate([previous] * 10 + [following] * 10)
    ]


class LossBenchmarkTests(unittest.TestCase):
    def test_uses_disjoint_contiguous_windows_and_never_crosses_gaps(self):
        data = trace("tr", "a", 0, 2, 10) + trace("tr", "a", 21, 7, 0)
        cases = link_loss.examples(data)
        self.assertEqual(
            [(case.first_second, case.previous_loss, case.high_loss) for case in cases],
            [(0, 2, True), (21, 7, False)],
        )
        only_gap = trace("tr", "b", 0, 3, 8)
        del only_gap[8]
        only_gap.append(link_loss.Observation("tr", "b", 20, 8))
        self.assertEqual(len(only_gap), 20)
        self.assertEqual(link_loss.examples(only_gap), [])

    def test_never_trains_on_the_held_out_topology(self):
        training = sum((trace("train", "a", 20 * i, 0, 20) for i in range(3)), [])
        test = trace("holdout", "c", 0, 0, 0)
        evaluated = link_loss.evaluate(training + test, holdout="holdout")
        model = evaluated["model"]["bins"][0]
        self.assertEqual(
            (model["training_windows"], model["positive"], model["probability"]),
            (3, 3, 0.8),
        )
        scored = evaluated["holdout"]
        self.assertEqual(
            (scored["scored"], scored["abstained"], scored["positive"]), (1, 0, 0)
        )
        self.assertAlmostEqual(scored["brier"]["learned"], 0.64)
        self.assertEqual(scored["brier"]["persistence"], 0)
        self.assertEqual(scored["confusion"]["learned"]["fp"], 1)

    def test_abstains_on_a_bin_without_enough_training_support(self):
        train = trace("train", "train-run", 0, 0, 0)
        test = trace("test", "test-run", 0, 35, 35)
        result = link_loss.evaluate(train + test, holdout="test")["holdout"]
        self.assertEqual(
            (result["windows"], result["scored"], result["abstained"]), (1, 0, 1)
        )
        self.assertTrue(all(x is None for x in result["brier"].values()))
        self.assertEqual(result["always_on"]["persistence"]["brier"], 0)
        self.assertEqual(result["always_on"]["persistence"]["confusion"]["tp"], 1)

    def test_rejects_duplicate_seconds_and_a_run_shared_by_topologies(self):
        row = link_loss.Observation("one", "run-a", 0, 0)
        conflict = link_loss.Observation("two", "run-a", 1, 0)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            link_loss.examples([row, row])
        with self.assertRaisesRegex(ValueError, "topologies"):
            link_loss.examples([row, conflict])

    def test_requires_a_nonempty_training_and_holdout_split(self):
        train = trace("train", "a", 0, 0, 0)
        for holdout in ("train", "missing"):
            with self.subTest(holdout=holdout), self.assertRaises(ValueError):
                link_loss.evaluate(train, holdout=holdout)

    def test_csv_enforces_only_documented_numeric_and_group_fields(self):
        header = "scenario,run,second,loss_pct\n"
        [row] = link_loss.parse_csv(io.StringIO(header + "case-b,run-a,1,0\n"))
        self.assertEqual(
            (row.scenario, row.run, row.second, row.loss_pct),
            ("case-b", "run-a", 1, 0.0),
        )
        for body in (
            "case-b,run-a,1,nan",
            "case-b,run-a,1,101",
            "case-b,run-a,1.0,0",
            "bad/<id>,run-a,1,0",
            "case-b,run-a,1,0,other",
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                link_loss.parse_csv(io.StringIO(header + body + "\n"))
        with self.assertRaises(ValueError):
            link_loss.parse_csv(
                io.StringIO("scenario,run,second,loss_pct,attenuation\n")
            )
