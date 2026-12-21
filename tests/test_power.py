"""Contract tests for spectrum measurements and anomaly state."""

import unittest
from unittest.mock import patch

from custom_components.spectrum_observatory import observation_clock
from custom_components.spectrum_observatory.power import (
    POWER_TTL,
    PowerFeed,
    SpectrumFrame,
)
from custom_components.spectrum_observatory.receiver_health import ReceiverWatch

NOW = 1_800_000_000


def payload(at=NOW, values=None, **changes):
    return {
        "source": "receiver_upstairs",
        "measured_at": at,
        "start_hz": 2_440_000_000,
        "step_hz": 20_000,
        "unit": "dBFS",
        "values_db": [-80.0] * 8 if values is None else values,
        **changes,
    }


class FrameTests(unittest.TestCase):
    def test_frequency_grid_and_peak(self):
        frame = SpectrumFrame.from_json(payload(values=[-90, -50, -80]), NOW)
        self.assertEqual(frame.grid, (2_440_000_000, 20_000, 3, "dBFS"))
        self.assertEqual(frame.peak, (2_440_020_000, -50))

    def test_rejects_bad_input(self):
        for changes in (
            {"source": "../../receiver"},
            {"values_db": [-80, float("nan")]},
            {"values_db": [-80, True]},
            {"values_db": [-80, 10**400]},
            {"values_db": [-80] * 513},
            {"step_hz": 0},
            {"start_hz": 100_000_000_000},
            {"unit": "percent"},
            {"measured_at": NOW - POWER_TTL - 1},
            {"measured_at": NOW + 6},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                SpectrumFrame.from_json(payload(**changes), NOW)


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.feed = PowerFeed()

    def submit(self, at, values=None, **changes):
        frame = SpectrumFrame.from_json(payload(at, values, **changes), at)
        self.feed.accept(frame, at)

    def status(self, now, source="receiver_upstairs"):
        return next(
            row["state"] for row in self.feed.summary(now) if row["id"] == source
        )

    def warm(self):
        for i in range(8):
            self.submit(NOW + i)

    def test_summary_tracks_learning_progress_independently_until_ready_or_stale(self):
        for index in range(8):
            self.submit(NOW + index)
            if index == 3:
                self.submit(NOW + index, source="other")
            rows = {row["id"]: row for row in self.feed.summary(NOW + index)}
            main = rows["receiver_upstairs"]
            self.assertEqual(main["baseline_frames"], index + 1)
            self.assertNotIn("baseline_reason", main)
            if index < 7:
                self.assertEqual(main["baseline_target"], 8)
            else:
                self.assertNotIn("baseline_target", main)
                self.assertEqual(main["state"], "observing")
            if index >= 3:
                self.assertEqual(rows["other"]["baseline_frames"], 1)
                self.assertEqual(rows["other"]["baseline_target"], 8)
        self.assertNotIn(
            "baseline_target", repr(self.feed.summary(NOW + 7 + POWER_TTL))
        )
        self.submit(NOW + 8 + POWER_TTL, source="other")
        [fresh] = [
            row
            for row in self.feed.summary(NOW + 8 + POWER_TTL)
            if row["state"] == "learning"
        ]
        self.assertEqual(
            (fresh["id"], fresh["baseline_frames"], fresh["baseline_target"]),
            ("other", 1, 8),
        )

    def test_learning_explanation_is_scoped_to_the_current_track(self):
        uid = "receiver_upstairs"
        stream = {
            "mode": "continuous",
            "session": "private",
            "sequence": 1,
            "window_s": 1,
        }
        for change, expected in (
            ({"step_hz": 1000}, "grid"),
            ({"unit": "dB relative"}, "unit"),
            ({"acquisition": {**stream, "session": "other"}}, "session"),
            ({"acquisition": {**stream, "sequence": 2, "window_s": 2}}, "capture"),
            ({"acquisition": None}, "capture"),
            ({"acquisition": {**stream, "sequence": 3}}, "initial"),
        ):
            with self.subTest(change=change):
                self.feed = PowerFeed()
                self.submit(NOW, acquisition=stream)
                self.submit(NOW + 1, **change)
                self.submit(NOW + 1, source="other")
                detail = self.feed.detail(uid, NOW + 1)
                self.assertEqual(detail["baseline_reason"], expected)
                self.assertEqual(detail["baseline_target"], 8)
                self.assertNotIn("private", repr(detail))
                self.assertEqual(
                    self.feed.detail("other", NOW + 1)["baseline_reason"], "initial"
                )
                self.assertNotIn("baseline_reason", repr(self.feed.summary(NOW + 1)))
                self.assertIsNone(self.feed.detail(uid, NOW + 1 + POWER_TTL))
                expired = NOW + 1 + POWER_TTL
                self.submit(expired, source="other")
                self.assertEqual(
                    self.feed.detail("other", expired)["baseline_reason"], "expired"
                )

    def test_reference_change_restarts_baseline_without_a_false_rise(self):
        settings = {"mode": "burst", "window_s": 0.1}
        a, b = ({**settings, "reference_id": key * 32} for key in ("a", "b"))
        for old, new in ((a, b), (settings, b), (a, settings)):
            self.feed = PowerFeed()
            for i in range(8):
                self.submit(NOW + i, acquisition=old)
            self.assertEqual(self.status(NOW + 7), "observing")
            for i in range(8, 11):
                self.submit(NOW + i, [-55] * 8, acquisition=new)
            self.assertEqual(self.status(NOW + 10), "learning")
            self.assertIsNone(self.feed.alarm(NOW + 10))
            detail = self.feed.detail("receiver_upstairs", NOW + 10)
            self.assertEqual(detail["baseline_reason"], "reference")
            self.assertNotIn("a" * 32, repr(detail))
            self.assertNotIn("b" * 32, repr(detail))
            self.assertEqual(len(detail["waterfall"]), 3)
            self.assertIsNone(detail["baseline_db"])
            for i in range(11, 19):
                self.submit(NOW + i, [-55 if i < 16 else -35] * 8, acquisition=new)
            self.assertTrue(self.feed.alarm(NOW + 18))
            learned = self.feed.detail("receiver_upstairs", NOW + 18)
            self.assertNotIn("baseline_reason", learned)
            self.assertNotIn("baseline_target", learned)
            self.submit(NOW + 19, acquisition=old)
            self.assertIsNone(self.feed.alarm(NOW + 19))
            self.assertEqual(self.status(NOW + 19), "learning")

    def test_malformed_reference_does_not_replace_baseline_or_relax_sequence(self):
        capture = {
            "mode": "continuous",
            "session": "current",
            "sequence": 1,
            "window_s": 1,
            "reference_id": "a" * 32,
        }
        self.submit(NOW, acquisition=capture)
        for value in (None, False, 12, {}, [], "a" * 31, "a" * 33, "A" * 32, "z" * 32):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "reference"),
            ):
                self.submit(
                    NOW + 1,
                    acquisition={**capture, "sequence": 2, "reference_id": value},
                )
        with self.assertRaisesRegex(ValueError, "sequence"):
            self.submit(NOW + 1, acquisition={**capture, "reference_id": "b" * 32})
        self.submit(NOW + 1, acquisition={**capture, "sequence": 2})
        self.assertEqual(
            len(self.feed.detail("receiver_upstairs", NOW + 1)["waterfall"]), 2
        )

    def test_resume_retires_alarm_baseline_and_candidate_but_preserves_sequence(self):
        uid = "receiver_upstairs"
        watch = ReceiverWatch([uid], started=0)

        def send(sequence, offset, high=False):
            at = NOW + offset
            data = payload(
                at,
                [-52, -52, -80, -80] if high else [-80] * 4,
                acquisition={
                    "mode": "continuous",
                    "session": "test",
                    "sequence": sequence,
                    "window_s": 1,
                },
            )
            return self.feed.accept(
                SpectrumFrame.from_json(data, at), at, steady_now=offset
            )

        with patch.object(observation_clock, "suspend_epoch", return_value=1) as epoch:
            for i in range(10):
                self.assertIsNone(send(i + 1, i, i >= 8))
            self.assertEqual(self.status(9), "candidate")
            epoch.return_value = 2
            self.assertIsNone(send(11, 10, True))
            self.assertEqual(self.status(10), "learning")
            self.assertEqual(self.feed.detail(uid, 10)["baseline_reason"], "continuity")
            self.assertIsNone(self.feed.alarm(10))
            for i in range(11, 20):
                self.assertIsNone(send(i + 1, i, i >= 18))
            rise = send(21, 20, True)
            self.assertIsNotNone(rise)
            self.assertTrue(self.feed.alarm(20))
            self.assertFalse(watch.snapshot(self.feed, 20, enabled=True)["fault"])
            frozen = rise.spectrum_data()
            epoch.return_value = 3
            self.assertIsNone(self.feed.alarm(21))
            self.assertIsNone(self.feed.next_expiry(21))
            self.assertIsNone(watch.deadline(self.feed, 21, enabled=True))
            self.assertTrue(watch.snapshot(self.feed, 21, enabled=True)["fault"])
            self.assertIsNone(self.feed.detail(uid, 21))
            [expired] = self.feed.summary(21)
            self.assertEqual(expired["state"], "stale")
            self.assertIsNone(expired["peak_db"])
            self.assertIsNone(expired["peak_hz"])
            with self.assertRaisesRegex(ValueError, "sequence"):
                send(21, 21)
            self.assertIsNone(send(22, 21))
            self.assertEqual(self.status(21), "learning")
            self.assertIsNone(self.feed.alarm(21))
            self.assertFalse(watch.snapshot(self.feed, 21, enabled=True)["fault"])
            detail = self.feed.detail(uid, 21)
            self.assertEqual(len(detail["waterfall"]), 1)
            self.assertIsNone(detail["baseline_db"])
            self.assertEqual(rise.spectrum_data(), frozen)

    def test_requires_consecutive_rise_on_same_bins(self):
        self.warm()
        self.assertEqual(self.status(NOW + 7), "observing")
        rise = [-80, -80, -55, -52, -80, -80, -80, -80]
        for i in (8, 9):
            self.submit(NOW + i, rise)
            self.assertEqual(self.status(NOW + i), "candidate")
        self.submit(NOW + 10, rise)
        self.assertEqual(self.status(NOW + 10), "elevated")
        self.assertTrue(self.feed.alarm(NOW + 10))
        detail = self.feed.detail("receiver_upstairs", NOW + 10)
        self.assertEqual(detail["baseline_db"][3], -80.0)
        self.assertEqual(detail["peak_hz"], 2_440_060_000)
        self.submit(NOW + 11)
        self.assertFalse(self.feed.alarm(NOW + 11))

    def test_moving_rise_does_not_trigger(self):
        self.warm()
        for i, start in enumerate((0, 2, 4, 0, 2, 4), start=8):
            self.submit(
                NOW + i, [-55 if start <= j < start + 2 else -80 for j in range(8)]
            )
        self.assertFalse(self.feed.alarm(NOW + 13))

    def test_empty_stale_or_learning_is_not_a_negative_alarm(self):
        self.assertIsNone(self.feed.alarm(NOW))
        self.submit(NOW)
        self.assertIsNone(self.feed.alarm(NOW))
        self.warm_from(NOW + 1)
        self.assertIsNone(self.feed.alarm(NOW + 7 + POWER_TTL + 1))
        self.assertEqual(self.status(NOW + 7 + POWER_TTL + 1), "stale")

    def warm_from(self, at):
        for i in range(7):
            self.submit(at + i)

    def test_changed_grid_or_gap_restarts_baseline(self):
        self.warm()
        self.submit(NOW + 8, step_hz=25_000)
        self.assertEqual(self.status(NOW + 8), "learning")
        detail = self.feed.detail("receiver_upstairs", NOW + 8)
        self.assertEqual(len(detail["waterfall"]), 1)
        self.submit(NOW + 8 + POWER_TTL + 1, step_hz=25_000)
        self.assertEqual(
            len(
                self.feed.detail("receiver_upstairs", NOW + 8 + POWER_TTL + 1)[
                    "waterfall"
                ]
            ),
            1,
        )

    def test_replay_and_source_flood_are_bounded(self):
        self.warm()
        with self.assertRaises(ValueError):
            self.submit(NOW + 7)
        for i in range(7):
            self.submit(NOW + 8, source=f"receiver_{i}")
        with self.assertRaises(ValueError):
            self.submit(NOW + 9, source="ninth")
        self.submit(NOW + 8 + POWER_TTL + 1, source="ninth")
        self.assertEqual(len(self.feed.summary(NOW + 8 + POWER_TTL + 1)), 8)

    def test_short_cadence_measurement_gap_restarts_learning_within_receipt_deadline(
        self,
    ):
        cadence = {"mode": "burst", "window_s": 0.1, "report_interval_s": 1}
        rise = [-80, -80, -55, -52, -80, -80, -80, -80]
        for i in range(10):
            body = payload(NOW + i, rise if i >= 8 else None, acquisition=cadence)
            self.feed.accept(
                SpectrumFrame.from_json(body, NOW + i), NOW + i, steady_now=i
            )
        self.assertEqual(self.status(9), "candidate")
        body = payload(NOW + 13, rise, acquisition=cadence)
        difference = self.feed.accept(
            SpectrumFrame.from_json(body, NOW + 10), NOW + 10, steady_now=10
        )
        self.assertIsNone(difference)
        self.assertEqual(self.status(10), "learning")
        self.assertIsNone(self.feed.alarm(10))

    def test_source_eviction_retains_still_admissible_measurement_cutoffs(self):
        feed = PowerFeed(expected=tuple(f"reserved_{n}" for n in range(6)))
        cadence = {"mode": "burst", "window_s": 0.1, "report_interval_s": 1}

        def accept(source, sample, wall, steady, *, profile=cadence):
            body = payload(NOW + sample, source=source, acquisition=profile)
            return feed.accept(
                SpectrumFrame.from_json(body, NOW + wall), NOW + wall, steady_now=steady
            )

        accept("fast_clock", 4, 0, 100)
        accept("old", 1, 1, 101)
        # Both tracks are stale for display but can still be replayed under a
        # longer-lived report profile. Waiting frees only the older cutoff.
        with self.assertRaisesRegex(ValueError, "limit"):
            accept("new", 6, 6, 106)
        accept("new", 36, 36, 136)
        self.assertEqual(
            {row["id"] for row in feed.summary(136)}, {"fast_clock", "new"}
        )
        with self.assertRaisesRegex(ValueError, "not newer"):
            accept("fast_clock", 4, 36, 136, profile=None)

    def test_history_is_bounded_and_sources_are_isolated(self):
        for i in range(100):
            self.submit(NOW + i)
        self.submit(NOW + 100, source="garage", values=[-55, -55])
        detail = self.feed.detail("receiver_upstairs", NOW + 100)
        self.assertLessEqual(len(detail["waterfall"]), 48)
        self.assertEqual(detail["values_db"], [-80.0] * 8)
        self.assertEqual(self.status(NOW + 100, "garage"), "learning")


if __name__ == "__main__":
    unittest.main()
