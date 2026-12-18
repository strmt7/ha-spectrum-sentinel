"""A sustained RF excursion should trigger one evidence record per receiver."""

import unittest

from custom_components.spectrum_observatory.power import PowerFeed, SpectrumFrame

T0 = 1_800_000_000
CENTER = 2_412_000_000
STEP = 20000
BASELINE = [-29, -80, -83, -85, -82, -82, -90, -91]
HIGH = [-29, -80, -53, -50, -82, -61, -68, -91]


class TestRiseEvidence(unittest.TestCase):
    def setUp(self):
        self.feed = PowerFeed()

    def submit(self, source, number, values, *, step=STEP, sequence=None, peaks=None):
        report = {
            "source": source,
            "measured_at": T0 + number,
            "start_hz": CENTER,
            "step_hz": step,
            "unit": "dBFS",
            "values_db": values,
            "acquisition": {
                "mode": "continuous",
                "window_s": 1,
                "report_interval_s": 1,
                "session": "fixture",
                "sequence": number if sequence is None else sequence,
            },
        }
        if peaks is not None:
            report["peak_hold_db"] = peaks
        now = report["measured_at"]
        return self.feed.accept(SpectrumFrame.from_json(report, now), now)

    def warm(self, source, *, peaks=None):
        for number in range(1, 9):
            self.assertIsNone(self.submit(source, number, BASELINE, peaks=peaks))

    def test_emits_largest_sustained_delta_and_its_contiguous_region(self):
        self.warm("receiver-a")
        self.assertIsNone(self.submit("receiver-a", 9, HIGH))
        self.assertIsNone(self.submit("receiver-a", 10, HIGH))
        hit = self.submit("receiver-a", 11, HIGH).event_data()
        self.assertEqual(hit["source"], "receiver-a")
        self.assertEqual(hit["measured_at"], T0 + 11)
        self.assertEqual(hit["frequency_hz"], CENTER + STEP * 3)
        self.assertEqual(
            [hit["hot_start_hz"], hit["hot_end_hz"]],
            [CENTER + STEP * 2, CENTER + STEP * 3],
        )
        self.assertEqual(hit["rise_db"], 35)
        self.assertEqual(hit["power_db"], -50)
        self.assertEqual(hit["baseline_db"], -85)
        self.assertEqual(hit["unit"], "dBFS")
        self.assertEqual(hit["held_frames"], 3)
        self.assertEqual(hit["step_hz"], STEP)
        self.assertEqual(hit["capture_mode"], "continuous")

    def test_preserves_admitted_bins_and_reference_after_receiver_grid_changes(self):
        self.warm("receiver-a")
        self.submit("receiver-a", 9, HIGH)
        self.submit("receiver-a", 10, HIGH)
        values = [*HIGH[:3], -49.987654, *HIGH[4:]]
        hit = self.submit("receiver-a", 11, values, peaks=[-4] * len(HIGH))
        original = hit.event_data()
        self.assertIsNone(self.submit("receiver-a", 12, BASELINE, step=2 * STEP))
        hit.spectrum_data()["reference_db"].clear()
        self.assertEqual(hit.event_data(), original)
        self.assertFalse(
            {"context_review", "radio_context", "evidence_id"} & original.keys()
        )
        self.assertEqual(
            hit.spectrum_data(),
            {
                "start_hz": CENTER,
                "step_hz": STEP,
                "unit": "dBFS",
                "values_db": values,
                "reference_db": BASELINE,
                "peak_hold_db": [-4] * len(HIGH),
                "acquisition": {
                    "mode": "continuous",
                    "window_s": 1,
                    "report_interval_s": 1,
                    "session": "fixture",
                    "sequence": 11,
                },
            },
        )

    def test_two_receivers_get_separate_edges_even_when_alarm_is_already_on(self):
        self.warm("receiver-a")
        self.warm("receiver-b")
        for number in (9, 10):
            self.assertIsNone(self.submit("receiver-a", number, HIGH))
            self.assertIsNone(
                self.submit("receiver-b", number, BASELINE if number == 9 else HIGH)
            )
        self.assertEqual(self.submit("receiver-a", 11, HIGH).frame.source, "receiver-a")
        self.assertTrue(self.feed.alarm(T0 + 11))
        self.assertIsNone(self.submit("receiver-b", 11, HIGH))
        self.assertIsNone(self.submit("receiver-a", 12, HIGH))
        self.assertEqual(self.submit("receiver-b", 12, HIGH).frame.source, "receiver-b")

    def test_only_a_new_excursion_rearms_that_receiver(self):
        self.warm("receiver-a")
        for number in (9, 10):
            self.submit("receiver-a", number, HIGH)
        self.assertIsNotNone(self.submit("receiver-a", 11, HIGH))
        self.assertIsNone(self.submit("receiver-a", 12, HIGH))
        self.assertIsNone(self.submit("receiver-a", 13, BASELINE))
        for number in (14, 15):
            self.assertIsNone(self.submit("receiver-a", number, HIGH))
        self.assertIsNotNone(self.submit("receiver-a", 16, HIGH))

    def test_a_gap_and_a_peak_only_burst_do_not_trigger(self):
        self.warm("receiver-a", peaks=[-4] * 8)
        self.assertIsNone(self.submit("receiver-a", 9, HIGH))
        self.assertIsNone(self.submit("receiver-a", 10, HIGH))
        self.assertIsNone(self.submit("receiver-a", 13, HIGH))
        self.assertIsNone(self.submit("receiver-a", 14, BASELINE, peaks=[-4] * 8))
        self.assertIs(self.feed.alarm(T0 + 14), False)

    def test_peak_only_frames_cannot_create_a_sustained_mean_rise(self):
        self.warm("receiver-a")
        for number in (9, 10, 11, 12):
            self.assertIsNone(
                self.submit("receiver-a", number, BASELINE, peaks=[-4] * 8)
            )
        self.assertIs(self.feed.alarm(T0 + 12), False)
