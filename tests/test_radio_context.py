"""The history joins only explicitly reported time and frequency ranges."""

import json
import unittest
from pathlib import Path

from custom_components.spectrum_observatory import radio_telemetry

NOW = 1_800_000_000
STEADY = 500
CENTER = 2_440_000_000
WIDTH = 2_000_000


def packet(**updates):
    return {
        "kind": "radio_telemetry",
        "version": 1,
        "source": "fixture-radio",
        "medium": "example-fsk",
        "measured_at": NOW,
        "center_hz": CENTER,
        "bandwidth_hz": WIDTH,
        "window_s": 10,
        "metrics": {"snr_db": 14, "loss_pct": 3},
        **updates,
    }


class RadioContextTests(unittest.TestCase):
    def setUp(self):
        self.feed = radio_telemetry.RadioTelemetry()

    def test_review_uses_exact_time_and_frequency_edges_and_no_bin_expansion(self):
        self.feed.accept(packet(), NOW, STEADY)
        for at, frequency, reason in (
            (NOW - 10, CENTER, "outside_window"),
            (NOW - 9.999, CENTER, "matched"),
            (NOW, CENTER - WIDTH / 2, "matched"),
            (NOW, CENTER + WIDTH / 2, "outside_band"),
            (NOW, CENTER + WIDTH / 2 + 1, "outside_band"),
            (NOW + 0.001, CENTER, "outside_window"),
        ):
            with self.subTest(at=at, frequency=frequency):
                event = {"measured_at": at, "frequency_hz": frequency, "step_hz": 20000}
                decision = self.feed.decision(event, NOW, STEADY)
                matches, review = self.feed.review(event, decision, NOW, STEADY)
                self.assertEqual(
                    matches,
                    self.feed.matching_rise(at, frequency, now=NOW, steady=STEADY),
                )
                self.assertEqual(review["at_detection"], [reason])
                [row] = review["at_export"]
                self.assertEqual(row["reason"], reason)
                self.assertEqual(bool(matches), reason == "matched")
                self.assertFalse(row["received_later"])
                self.assertNotIn("fixture-radio", repr(review))

    def test_clock_skew_expiry_and_equal_receipt_clocks_preserve_decision(self):
        event = {"measured_at": NOW, "frequency_hz": CENTER}
        self.feed.accept(packet(measured_at=NOW + 1), NOW, STEADY)
        decision = self.feed.decision(event, NOW, STEADY)
        self.feed.accept(packet(source="other"), NOW, STEADY)
        matches, review = self.feed.review(event, decision, NOW + 1, STEADY + 1)
        self.assertEqual(review["at_detection"], ["future_end"])
        self.assertEqual(
            [r["received_later"] for r in review["at_export"]], [False, True]
        )
        self.assertEqual([r["context_index"] for r in review["at_export"]], [0, 1])
        self.assertEqual(len(matches), 2)
        review["at_detection"].clear()
        matches, review = self.feed.review(event, decision, NOW - 5, STEADY + 180)
        self.assertFalse(matches)
        self.assertEqual(review["at_detection"], ["future_end"])
        for row in review["at_export"]:
            self.assertEqual(set(row), {"reason", "received_later"})
            self.assertEqual(row["reason"], "expired")

    def test_browser_review_matches_radio_decision_and_later_export(self):
        html = (
            Path(__file__).with_name("sidebar_preview.html").read_text(encoding="utf-8")
        )
        _, marker, tail = html.partition(
            '<script type="application/json" id="review-example">'
        )
        self.assertTrue(marker)
        example = json.loads(tail.partition("</script>")[0])
        event = example["rise"]
        self.assertRegex(event["source"], radio_telemetry.SOURCE_ID)
        self.assertEqual(event["received_at"], NOW - 11.5)
        self.assertEqual(example["exported_at"], NOW)
        # This source is half a second ahead when HA detects the rise.
        self.feed.accept(
            packet(
                source="Monitor",
                measured_at=NOW - 11,
                window_s=5,
                center_hz=None,
                bandwidth_hz=None,
            ),
            NOW - 12,
            STEADY - 12,
        )
        decision = self.feed.decision(event, event["received_at"], STEADY - 11.5)
        self.feed.accept(
            packet(
                source="Bridge-1",
                medium="FSK",
                measured_at=NOW - 8,
                center_hz=2437000000,
                metrics={"snr_db": 14},
            ),
            NOW - 7,
            STEADY - 7,
        )
        matches, review = self.feed.review(
            event, decision, example["exported_at"], STEADY
        )
        self.assertEqual(matches, example["radio_context"])
        self.assertEqual(review, example["context_review"])

    def test_noisy_route_explains_latest_failure_without_losing_quiet_match(self):
        event = {"measured_at": NOW, "frequency_hz": CENTER}
        self.feed.accept(packet(source="quiet"), NOW, STEADY)
        decision = self.feed.decision(event, NOW, STEADY)
        for i in range(33):
            self.feed.accept(
                packet(measured_at=NOW + i, window_s=1), NOW + i, STEADY + i
            )
        matches, review = self.feed.review(event, decision, NOW + 32, STEADY + 32)
        self.assertEqual([r["id"] for r in matches], ["quiet"])
        self.assertEqual(
            [r["reason"] for r in review["at_export"]], ["outside_window", "matched"]
        )
        self.assertEqual(review["at_export"][0]["measured_at"], NOW + 32)

    def test_requires_both_reported_window_and_span(self):
        self.feed.accept(packet(), NOW, STEADY)
        for invalid in (
            packet(source="unknown-span", bandwidth_hz=None),
            packet(source="unknown-window", window_s=None, metrics={"rssi_dbm": -70}),
            packet(source="other-band", center_hz=CENTER + WIDTH),
            packet(source="other-time", measured_at=NOW - 16),
        ):
            self.feed.accept(invalid, NOW, STEADY)
        [related] = self.feed.matching_rise(NOW - 9, CENTER, now=NOW, steady=STEADY)
        self.assertEqual(related["id"], "fixture-radio")
        self.assertEqual(related["metrics"], {"snr_db": 14.0, "loss_pct": 3.0})
        related["metrics"].clear()
        self.assertEqual(len(self.feed.summary(STEADY)[0]["metrics"]), 2)

    def test_nonoverlapping_edges_do_not_get_rounded_into_the_report(self):
        self.feed.accept(packet(), NOW, STEADY)
        for at, frequency in (
            (NOW - 10, CENTER),
            (NOW + 1, CENTER),
            (NOW, CENTER + WIDTH // 2),
            (NOW, CENTER - WIDTH // 2 - 1),
        ):
            with self.subTest(at=at, frequency=frequency):
                self.assertFalse(
                    self.feed.matching_rise(
                        at, frequency, now=NOW + 1, steady=STEADY + 1
                    )
                )
        self.assertEqual(
            len(
                self.feed.matching_rise(
                    NOW, CENTER - WIDTH // 2, now=NOW, steady=STEADY
                )
            ),
            1,
        )

    def test_late_report_is_visible_only_after_its_window_ends(self):
        self.feed.accept(packet(measured_at=NOW + 2), NOW, STEADY)
        self.assertEqual(
            self.feed.matching_rise(NOW, CENTER, now=NOW + 1, steady=STEADY + 1), []
        )
        [related] = self.feed.matching_rise(NOW, CENTER, now=NOW + 2, steady=STEADY + 2)
        self.assertEqual(related["measured_at"], NOW + 2)

    def test_replaces_latest_observation_without_replacing_the_context(self):
        self.feed.accept(packet(), NOW, STEADY)
        self.feed.accept(
            packet(measured_at=NOW + 3, center_hz=CENTER + WIDTH), NOW + 3, STEADY + 3
        )
        [related] = self.feed.matching_rise(
            NOW, CENTER, now=NOW + 60, steady=STEADY + 60
        )
        self.assertEqual(related["measured_at"], NOW)
        self.assertEqual(self.feed.summary(STEADY + 60)[0]["state"], "stale")
        ttl = radio_telemetry.CONTEXT_TTL
        self.assertEqual(
            self.feed.matching_rise(NOW, CENTER, now=NOW + 60, steady=STEADY + ttl), []
        )

    def test_shortest_window_tie_breaks_by_earliest_end_after_newer_rejections(self):
        for i in range(32):
            self.feed.accept(
                packet(
                    measured_at=NOW + i,
                    window_s=40,
                    center_hz=CENTER if i < 31 else CENTER + WIDTH,
                ),
                NOW + i,
                STEADY + i,
            )
        event = {"measured_at": NOW, "frequency_hz": CENTER}
        decision = self.feed.decision(event, NOW + 31, STEADY + 31)
        matches, review = self.feed.review(event, decision, NOW + 31, STEADY + 31)
        self.assertEqual(matches[0]["measured_at"], NOW)
        self.assertEqual(review["at_export"][0]["measured_at"], NOW)
        self.assertEqual(review["at_export"][0]["reason"], "matched")

    def test_picks_narrowest_observation_window_for_a_source(self):
        self.feed.accept(packet(window_s=2), NOW, STEADY)
        self.feed.accept(packet(measured_at=NOW + 1, window_s=10), NOW + 1, STEADY + 1)
        [related] = self.feed.matching_rise(
            NOW - 1, CENTER, now=NOW + 1, steady=STEADY + 1
        )
        self.assertEqual(related["window_s"], 2)
        self.assertEqual(related["measured_at"], NOW)

    def test_caps_context_per_source_without_evicting_another_sources_history(self):
        self.feed.accept(packet(source="quiet"), NOW, STEADY)
        for i in range(radio_telemetry.CONTEXT_REPORTS + 1):
            self.feed.accept(
                packet(measured_at=NOW + i, window_s=1), NOW + i, STEADY + i
            )
        [related] = self.feed.matching_rise(NOW, CENTER, now=NOW + i, steady=STEADY + i)
        self.assertEqual(related["id"], "quiet")
        [oldest] = self.feed.matching_rise(
            NOW + 1, CENTER, now=NOW + i, steady=STEADY + i
        )
        self.assertEqual(oldest["id"], "fixture-radio")
        self.assertEqual(oldest["measured_at"], NOW + 1)

    def test_source_eviction_retires_only_its_context(self):
        self.feed.accept(packet(source="retired"), NOW, STEADY)
        for i in range(radio_telemetry.RADIO_SOURCE_LIMIT - 1):
            self.feed.accept(packet(source=f"other-{i}"), NOW, STEADY)
        gap = radio_telemetry.RADIO_TTL + 1
        self.feed.accept(
            packet(source="new", measured_at=NOW + gap), NOW + gap, STEADY + gap
        )
        matches = self.feed.matching_rise(
            NOW, CENTER, now=NOW + gap, steady=STEADY + gap
        )
        self.assertEqual(
            {row["id"] for row in matches},
            {f"other-{i}" for i in range(radio_telemetry.RADIO_SOURCE_LIMIT - 1)},
        )

    def test_retains_fractional_edges_of_an_integer_bandwidth(self):
        self.feed.accept(packet(bandwidth_hz=1), NOW, STEADY)
        self.assertTrue(
            self.feed.matching_rise(NOW, CENTER - 0.5, now=NOW, steady=STEADY)
        )
        self.assertFalse(
            self.feed.matching_rise(NOW, CENTER + 0.5, now=NOW, steady=STEADY)
        )

    def test_rejects_invalid_spans(self):
        for changes in (
            {"bandwidth_hz": True},
            {"bandwidth_hz": 0},
            {"bandwidth_hz": 1.5},
            {"center_hz": None},
            {"center_hz": 1},
            {"center_hz": 10**12},
        ):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(ValueError, "bandwidth"),
            ):
                self.feed.accept(packet(**changes), NOW, STEADY)
